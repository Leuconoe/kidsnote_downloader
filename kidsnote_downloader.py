#!/usr/bin/env python3

import getpass
import base64
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import requests


LOGIN_PAGE_URL = "https://www.kidsnote.com/login"
LOGIN_POST_URL = "https://www.kidsnote.com/kr/login"
ME_INFO_URL = "https://www.kidsnote.com/api/v1/me/info/"
API_BASE = "https://www.kidsnote.com/api/v1_2"
DEFAULT_PAGE_SIZE = 500
DEFAULT_TZ = "Asia/Seoul"
DEFAULT_OUTPUT_DIR = Path("downloads")
STATE_PATH = Path(".kidsnote_state.json")
STATE_PREFIX = "KNSTATE1:"
STATE_OBFUSCATION_KEY = b"kidsnote-local-obfuscation-v1"
MEDIA_INDEX_FILENAME = ".kidsnote_media_index.json"
ENV_PATHS = (Path(".env"),)
SUPPORTED_ENV_KEYS = {
    "KIDSNOTE_USERNAME",
    "KIDSNOTE_PASSWORD",
    "KIDSNOTE_STORAGE_PATH",
    "KIDSNOTE_CHILD_ID",
    "KIDSNOTE_CHILD_NAME",
    "KIDSNOTE_ENROLLMENT_ID",
    "KIDSNOTE_CENTER_ID",
    "KIDSNOTE_CLASS_ID",
    "KIDSNOTE_CLS",
    "KIDSNOTE_CENTER_NAME",
    "KIDSNOTE_CLASS_NAME",
    "KIDSNOTE_AFFILIATION",
    "KIDSNOTE_DOWNLOAD_MODE",
}


@dataclass
class AffiliationOption:
    label: str
    center_id: int | None
    cls: int | None
    enrollment_id: int | None


def to_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return int(stripped)
        except ValueError:
            return None
    return None


def prompt_choice(title: str, options: list[str], default_index: int = 0) -> int:
    if not options:
        raise ValueError("No options provided.")

    print(f"\n{title}")
    for idx, option in enumerate(options, start=1):
        marker = " (default)" if idx - 1 == default_index else ""
        print(f"  {idx}. {option}{marker}")

    while True:
        raw = input(f"Select [1-{len(options)}] (Enter for default): ").strip()
        if not raw:
            return default_index
        if raw.isdigit():
            selected = int(raw) - 1
            if 0 <= selected < len(options):
                return selected
        print("Invalid selection. Try again.")


def read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key in SUPPORTED_ENV_KEYS:
            result[key] = value

    return result


def load_settings() -> dict[str, str]:
    settings: dict[str, str] = {}
    for env_path in ENV_PATHS:
        settings.update(read_env_file(env_path))

    for key in SUPPORTED_ENV_KEYS:
        value = os.getenv(key)
        if value:
            settings[key] = value.strip()
    return settings


def parse_optional_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def parse_next_page_value(next_value: Any) -> tuple[str | None, str | None]:
    if next_value is None:
        return None, None

    value = str(next_value).strip()
    if not value:
        return None, None

    if value.startswith("http://") or value.startswith("https://"):
        parsed = urlparse(value)
        page_raw = parse_qs(parsed.query).get("page")
        page = page_raw[0] if page_raw else None
        return value, page

    if value.startswith("?"):
        parsed = urlparse(value)
        page_raw = parse_qs(parsed.query).get("page")
        page = page_raw[0] if page_raw else None
        return None, page

    return None, value


def is_http_url(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith("http://") or lowered.startswith("https://")


def resolve_media_url(value: Any, preferred_keys: tuple[str, ...]) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if is_http_url(stripped) else None

    if isinstance(value, dict):
        for key in preferred_keys:
            candidate = value.get(key)
            if isinstance(candidate, str):
                stripped = candidate.strip()
                if is_http_url(stripped):
                    return stripped
        for candidate in value.values():
            resolved = resolve_media_url(candidate, preferred_keys)
            if resolved:
                return resolved
        return None

    if isinstance(value, list):
        for item in value:
            resolved = resolve_media_url(item, preferred_keys)
            if resolved:
                return resolved
        return None

    return None


def obfuscate_text(raw_text: str) -> str:
    raw_bytes = raw_text.encode("utf-8")
    mixed = bytes(
        byte ^ STATE_OBFUSCATION_KEY[index % len(STATE_OBFUSCATION_KEY)]
        for index, byte in enumerate(raw_bytes)
    )
    encoded = base64.urlsafe_b64encode(mixed).decode("ascii")
    return f"{STATE_PREFIX}{encoded}"


def deobfuscate_text(obfuscated_text: str) -> str:
    if not obfuscated_text.startswith(STATE_PREFIX):
        raise ValueError("Invalid state format")

    payload = obfuscated_text[len(STATE_PREFIX) :]
    mixed = base64.urlsafe_b64decode(payload.encode("ascii"))
    raw_bytes = bytes(
        byte ^ STATE_OBFUSCATION_KEY[index % len(STATE_OBFUSCATION_KEY)]
        for index, byte in enumerate(mixed)
    )
    return raw_bytes.decode("utf-8")


def read_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    try:
        obfuscated_text = STATE_PATH.read_text(encoding="utf-8").strip()
        raw_text = deobfuscate_text(obfuscated_text)
        state = json.loads(raw_text)
        if isinstance(state, dict):
            return state
        return {}
    except Exception:
        return {}


def write_state(state: dict[str, Any]) -> None:
    raw_text = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    obfuscated_text = obfuscate_text(raw_text)
    STATE_PATH.write_text(obfuscated_text, encoding="utf-8")
    try:
        os.chmod(STATE_PATH, 0o600)
    except OSError:
        pass


def sanitize_filename(name: str) -> str:
    sanitized = re.sub(r"[\\/:*?\"<>|]", "_", name)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    return sanitized[:150] if len(sanitized) > 150 else sanitized


def parse_iso8601(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def set_file_mtime(path: Path, timestamp_source: str | None) -> None:
    dt = parse_iso8601(timestamp_source)
    if dt is None:
        return
    unix_time = dt.timestamp()
    os.utime(path, (unix_time, unix_time))


def build_api_preview_url(
    *,
    child_id: int,
    kind: str,
    center_id: int | None,
    cls: int | None,
    page_size: int,
    tz: str,
) -> str:
    query_parts = [
        f"page_size={page_size}",
        f"tz={quote(tz)}",
    ]
    if center_id is not None:
        query_parts.append(f"center_id={center_id}")
    if cls is not None:
        query_parts.append(f"cls={cls}")
    query_parts.append(f"child={child_id}")
    return f"{API_BASE}/children/{child_id}/{kind}/?{'&'.join(query_parts)}"


def request_with_retry(
    session: requests.Session,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    data: dict[str, Any] | None = None,
    stream: bool = False,
    timeout: int = 30,
    retries: int = 3,
) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = session.request(
                method=method,
                url=url,
                params=params,
                headers=headers,
                data=data,
                timeout=timeout,
                stream=stream,
            )
            if response.status_code >= 500 and attempt < retries:
                time.sleep(1.2 * attempt)
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            last_error = error
            if attempt < retries:
                time.sleep(1.2 * attempt)
                continue
            raise

    assert last_error is not None
    raise last_error


class KidsnoteClient:
    def __init__(self) -> None:
        self.session = requests.Session()

    def login(self, username: str, password: str) -> None:
        request_with_retry(self.session, "GET", LOGIN_PAGE_URL, timeout=30)
        payload = {
            "username": username,
            "password": password,
            "remember_me": "on",
        }
        _ = request_with_retry(
            self.session,
            "POST",
            LOGIN_POST_URL,
            data=payload,
            timeout=30,
        )
        _ = self.me_info()

    def me_info(self) -> dict[str, Any]:
        response = request_with_retry(self.session, "GET", ME_INFO_URL, timeout=30)
        data = response.json()
        if "children" not in data:
            raise RuntimeError("Login check failed: children not found in profile response.")
        return data

    def fetch_items(
        self,
        *,
        child_id: int,
        kind: str,
        center_id: int | None,
        cls: int | None,
        enrollment_id: int | None,
        page_size: int = DEFAULT_PAGE_SIZE,
        tz: str = DEFAULT_TZ,
    ) -> list[dict[str, Any]]:
        endpoint = f"{API_BASE}/children/{child_id}/{kind}/"
        params: dict[str, Any] = {
            "page_size": page_size,
            "tz": tz,
            "child": child_id,
        }
        if center_id is not None:
            params["center_id"] = center_id
        if cls is not None:
            params["cls"] = cls

        headers: dict[str, str] = {}
        if enrollment_id is not None:
            headers["X-ENROLLMENT"] = str(enrollment_id)

        all_results: list[dict[str, Any]] = []
        page_cursor: str | None = None
        next_url: str | None = None

        while True:
            if next_url:
                response = request_with_retry(
                    self.session,
                    "GET",
                    next_url,
                    headers=headers,
                    timeout=40,
                )
            else:
                page_params = dict(params)
                if page_cursor:
                    page_params["page"] = page_cursor
                response = request_with_retry(
                    self.session,
                    "GET",
                    endpoint,
                    params=page_params,
                    headers=headers,
                    timeout=40,
                )

            payload = response.json()
            if isinstance(payload, list):
                all_results.extend([item for item in payload if isinstance(item, dict)])
                break

            if not isinstance(payload, dict):
                break

            results = payload.get("results", [])
            if isinstance(results, list):
                all_results.extend([item for item in results if isinstance(item, dict)])

            parsed_next_url, parsed_page = parse_next_page_value(payload.get("next"))
            if parsed_next_url is None and parsed_page is None:
                break
            next_url = parsed_next_url
            page_cursor = parsed_page

        return all_results


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def load_media_index(output_root: Path) -> dict[str, str]:
    index_path = output_root / MEDIA_INDEX_FILENAME
    if not index_path.exists():
        return {}
    try:
        payload = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return {}
        result: dict[str, str] = {}
        for key, value in payload.items():
            if isinstance(key, str) and isinstance(value, str):
                result[key] = value
        return result
    except Exception:
        return {}


def save_media_index(output_root: Path, media_index: dict[str, str]) -> None:
    index_path = output_root / MEDIA_INDEX_FILENAME
    index_path.write_text(json.dumps(media_index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def is_media_already_downloaded(output_root: Path, media_index: dict[str, str], media_url: str) -> bool:
    relative_path = media_index.get(media_url)
    if not relative_path:
        return False
    return (output_root / relative_path).exists()


def register_media(output_root: Path, media_index: dict[str, str], media_url: str, file_path: Path) -> None:
    if not file_path.exists():
        return
    relative = file_path.relative_to(output_root)
    media_index[media_url] = str(relative).replace("\\", "/")


def download_binary(session: requests.Session, url: str, destination: Path) -> bool:
    if destination.exists():
        return False

    response = request_with_retry(session, "GET", url, stream=True, timeout=60)
    with destination.open("wb") as file:
        for chunk in response.iter_content(chunk_size=1024 * 128):
            if chunk:
                file.write(chunk)
    return True


def write_text_if_missing(path: Path, content: str, modified: str | None) -> bool:
    if path.exists():
        return False
    path.write_text(content, encoding="utf-8")
    set_file_mtime(path, modified)
    return True


def build_report_description(report: dict[str, Any]) -> str:
    author = (report.get("author") or {}).get("name", "")
    lines = [
        f"id: {report.get('id', '')}",
        f"date_written: {report.get('date_written', '')}",
        f"class: {report.get('class_name', '')}",
        f"child: {report.get('child_name', '')}",
        f"teacher: {author}",
        f"weather: {report.get('weather', '')}",
        "",
        str(report.get("content", "")),
    ]
    return "\n".join(lines).strip() + "\n"


def build_album_description(album: dict[str, Any]) -> str:
    lines = [
        f"id: {album.get('id', '')}",
        f"title: {album.get('title', '')}",
        f"child: {album.get('child_name', '')}",
        f"class: {album.get('class_name', '')}",
        "",
        str(album.get("content", "")),
    ]
    return "\n".join(lines).strip() + "\n"


def get_day_folder(root: Path, prefix: str, created: str | None) -> Path:
    dt = parse_iso8601(created)
    if dt is None:
        return root / prefix / "unknown-month" / "unknown-day"
    month = dt.strftime("%Y-%m")
    day = dt.strftime("%Y-%m-%d")
    return root / prefix / f"{prefix}-{month}" / day


def save_reports(
    session: requests.Session,
    output_root: Path,
    reports: list[dict[str, Any]],
    media_index: dict[str, str],
) -> None:
    print(f"Saving reports: {len(reports)} item(s)")
    for report in reports:
        created = report.get("created")
        modified = report.get("modified")
        report_id = report.get("id", "unknown")

        folder = get_day_folder(output_root, "Report", created)
        ensure_dir(folder)

        desc_name = f"report-{report_id}-description.txt"
        desc_path = folder / sanitize_filename(desc_name)
        write_text_if_missing(desc_path, build_report_description(report), modified)

        video_url = report.get("attached_video")
        if video_url:
            video_url_str = resolve_media_url(video_url, ("original", "high", "low", "url", "src"))
            if not video_url_str:
                print(f"Skip report video without valid URL (report id: {report_id})")
            elif not is_media_already_downloaded(output_root, media_index, video_url_str):
                video_path = folder / sanitize_filename(f"V_{report_id}.mp4")
                if download_binary(session, video_url_str, video_path):
                    set_file_mtime(video_path, modified)
                register_media(output_root, media_index, video_url_str, video_path)

        images = report.get("attached_images") or []
        for index, image in enumerate(images, start=1):
            image_url = image.get("original")
            if not image_url:
                continue
            image_url_str = str(image_url)
            if is_media_already_downloaded(output_root, media_index, image_url_str):
                continue
            image_path = folder / sanitize_filename(f"P_{report_id}_{index}.jpg")
            if download_binary(session, image_url_str, image_path):
                set_file_mtime(image_path, modified)
            register_media(output_root, media_index, image_url_str, image_path)


def save_albums(
    session: requests.Session,
    output_root: Path,
    albums: list[dict[str, Any]],
    media_index: dict[str, str],
) -> None:
    print(f"Saving albums: {len(albums)} item(s)")
    for album in albums:
        created = album.get("created")
        modified = album.get("modified")
        album_id = album.get("id", "unknown")

        folder = get_day_folder(output_root, "Album", created)
        ensure_dir(folder)

        desc_name = f"album-{album_id}-description.txt"
        desc_path = folder / sanitize_filename(desc_name)
        write_text_if_missing(desc_path, build_album_description(album), modified)

        video_url = album.get("attached_video")
        if video_url:
            video_url_str = resolve_media_url(video_url, ("original", "high", "low", "url", "src"))
            if not video_url_str:
                print(f"Skip album video without valid URL (album id: {album_id})")
            elif not is_media_already_downloaded(output_root, media_index, video_url_str):
                video_path = folder / sanitize_filename(f"V_{album_id}.mp4")
                if download_binary(session, video_url_str, video_path):
                    set_file_mtime(video_path, modified)
                register_media(output_root, media_index, video_url_str, video_path)

        images = album.get("attached_images") or []
        for index, image in enumerate(images, start=1):
            image_url = image.get("original")
            if not image_url:
                continue
            image_url_str = str(image_url)
            if is_media_already_downloaded(output_root, media_index, image_url_str):
                continue
            image_path = folder / sanitize_filename(f"A_{album_id}_{index}.jpg")
            if download_binary(session, image_url_str, image_path):
                set_file_mtime(image_path, modified)
            register_media(output_root, media_index, image_url_str, image_path)


def build_affiliation_options(child: dict[str, Any]) -> list[AffiliationOption]:
    options: list[AffiliationOption] = []
    enrollments = child.get("enrollment") or []
    for enrollment in enrollments:
        center_name = enrollment.get("center_name") or f"center:{enrollment.get('center_id', '')}"
        class_name = enrollment.get("class_name") or f"class:{enrollment.get('belong_to_class', '')}"
        label = f"{center_name} / {class_name}"
        options.append(
            AffiliationOption(
                label=label,
                center_id=to_int(enrollment.get("center_id")),
                cls=to_int(enrollment.get("belong_to_class")),
                enrollment_id=to_int(enrollment.get("id")),
            )
        )

    options.append(
        AffiliationOption(
            label="Memories (center/class independent)",
            center_id=None,
            cls=None,
            enrollment_id=None,
        )
    )
    return options


def prompt_credentials(state: dict[str, Any], settings: dict[str, str]) -> tuple[str, str]:
    username_from_env = settings.get("KIDSNOTE_USERNAME")
    password_from_env = settings.get("KIDSNOTE_PASSWORD")
    if username_from_env and password_from_env:
        print("Credentials loaded from env. Skipping credential prompt.")
        return username_from_env, password_from_env

    username = state.get("username")
    password = state.get("password")

    if username and password:
        print("Saved credentials found. Skipping credential prompt.")
        return str(username), str(password)

    print("No saved credentials found. Please enter your Kidsnote account.")
    username = input("Username: ").strip()
    password = getpass.getpass("Password: ").strip()
    if not username or not password:
        raise RuntimeError("Username/password is required.")

    state["username"] = username
    state["password"] = password
    write_state(state)
    print(f"Credentials saved to {STATE_PATH}.")
    return username, password


def select_child(
    children: list[dict[str, Any]],
    state: dict[str, Any],
    settings: dict[str, str],
) -> dict[str, Any]:
    if not children:
        raise RuntimeError("No children found in this account.")

    env_child_id = parse_optional_int(settings.get("KIDSNOTE_CHILD_ID"))
    if env_child_id is not None:
        for child in children:
            child_id = parse_optional_int(str(child.get("id", "")))
            if child_id == env_child_id:
                print(f"Child selected from env: {child.get('name')} (id={env_child_id})")
                return child
        raise RuntimeError(f"KIDSNOTE_CHILD_ID={env_child_id} not found in account children.")

    env_child_name = settings.get("KIDSNOTE_CHILD_NAME")
    if env_child_name:
        matches = [child for child in children if str(child.get("name", "")) == env_child_name]
        if len(matches) == 1:
            selected = matches[0]
            print(f"Child selected from env: {selected.get('name')} (id={selected.get('id')})")
            return selected
        if len(matches) > 1:
            raise RuntimeError(
                f"KIDSNOTE_CHILD_NAME={env_child_name} matched multiple children. Use KIDSNOTE_CHILD_ID."
            )
        raise RuntimeError(f"KIDSNOTE_CHILD_NAME={env_child_name} not found in account children.")

    labels = [f"{child.get('name', 'Unknown')} (id={child.get('id')})" for child in children]
    default_child_id = state.get("last_child_id")
    default_index = 0
    for idx, child in enumerate(children):
        if child.get("id") == default_child_id:
            default_index = idx
            break

    if len(children) == 1:
        selected = children[0]
        print(f"Child selected automatically: {labels[0]}")
        return selected

    selected_index = prompt_choice("Select child", labels, default_index=default_index)
    return children[selected_index]


def select_affiliation(
    child: dict[str, Any],
    state: dict[str, Any],
    settings: dict[str, str],
) -> AffiliationOption:
    options = build_affiliation_options(child)
    enrollments = child.get("enrollment") or []
    memory_option = options[-1]

    env_affiliation = (settings.get("KIDSNOTE_AFFILIATION") or "").strip().lower()
    if env_affiliation in {"memory", "memories"}:
        print("Affiliation selected from env: Memories")
        return memory_option

    env_enrollment_id = parse_optional_int(settings.get("KIDSNOTE_ENROLLMENT_ID"))
    if env_enrollment_id is not None:
        for option in options:
            if option.enrollment_id == env_enrollment_id:
                print(f"Affiliation selected from env enrollment id: {option.label}")
                return option
        raise RuntimeError(
            f"KIDSNOTE_ENROLLMENT_ID={env_enrollment_id} not found for child {child.get('name', '')}."
        )

    env_center_id = parse_optional_int(settings.get("KIDSNOTE_CENTER_ID"))
    env_class_id = parse_optional_int(settings.get("KIDSNOTE_CLASS_ID") or settings.get("KIDSNOTE_CLS"))
    if env_center_id is not None and env_class_id is not None:
        for option in options:
            if option.center_id == env_center_id and option.cls == env_class_id:
                print(f"Affiliation selected from env center/class: {option.label}")
                return option
        raise RuntimeError(
            "KIDSNOTE_CENTER_ID/KIDSNOTE_CLASS_ID did not match child affiliation."
        )

    env_center_name = settings.get("KIDSNOTE_CENTER_NAME")
    env_class_name = settings.get("KIDSNOTE_CLASS_NAME")
    if env_center_name and env_class_name:
        for option in options:
            if env_center_name in option.label and env_class_name in option.label:
                print(f"Affiliation selected from env name: {option.label}")
                return option
        raise RuntimeError(
            "KIDSNOTE_CENTER_NAME/KIDSNOTE_CLASS_NAME did not match child affiliation."
        )

    if not enrollments:
        print("No enrollment found for this child. Defaulting to Memories.")
        return memory_option

    if env_affiliation in {"enrollment", "school", "class"}:
        print(f"Affiliation selected from env: {options[0].label}")
        return options[0]

    default_enrollment_id = state.get("last_enrollment_id")
    default_index = 0
    for idx, option in enumerate(options):
        if option.enrollment_id == default_enrollment_id:
            default_index = idx
            break

    selected_index = prompt_choice(
        f"Select affiliation for {child.get('name', 'child')}",
        [option.label for option in options],
        default_index=default_index,
    )
    return options[selected_index]


def select_mode(state: dict[str, Any], settings: dict[str, str]) -> str:
    modes = ["all", "report", "album"]
    labels = ["Reports + Albums", "Reports only", "Albums only"]

    env_mode_raw = (settings.get("KIDSNOTE_DOWNLOAD_MODE") or "").strip().lower()
    env_mode_aliases = {
        "both": "all",
        "all": "all",
        "report": "report",
        "reports": "report",
        "album": "album",
        "albums": "album",
    }
    env_mode = env_mode_aliases.get(env_mode_raw)
    if env_mode:
        print(f"Download mode selected from env: {env_mode}")
        return env_mode
    if env_mode_raw:
        raise RuntimeError(
            "KIDSNOTE_DOWNLOAD_MODE must be one of: all, report, album, both, reports, albums."
        )

    default_mode = state.get("last_mode", "all")
    default_index = modes.index(default_mode) if default_mode in modes else 0
    selected_index = prompt_choice("Select download mode", labels, default_index=default_index)
    return modes[selected_index]


def run() -> None:
    print("Kidsnote downloader (interactive, no arguments)")
    print("- Uses direct login to fetch API metadata")
    print(f"- Uses page_size={DEFAULT_PAGE_SIZE} for report/album fetch")

    settings = load_settings()
    state = read_state()
    username, password = prompt_credentials(state, settings)

    client = KidsnoteClient()
    print("Logging in...")
    client.login(username, password)
    profile = client.me_info()

    children = profile.get("children") or []
    selected_child = select_child(children, state, settings)
    child_id = int(selected_child["id"])
    child_name = str(selected_child.get("name", child_id))

    affiliation = select_affiliation(selected_child, state, settings)
    mode = select_mode(state, settings)

    storage_root_setting = settings.get("KIDSNOTE_STORAGE_PATH")
    storage_root = Path(storage_root_setting).expanduser() if storage_root_setting else DEFAULT_OUTPUT_DIR
    output_root = storage_root / sanitize_filename(child_name)
    ensure_dir(output_root)
    media_index = load_media_index(output_root)

    print("\nSelection summary")
    print(f"- child: {child_name} ({child_id})")
    print(f"- affiliation: {affiliation.label}")
    print(f"- mode: {mode}")
    print(f"- output: {output_root}")

    if mode in ("all", "report"):
        report_url = build_api_preview_url(
            child_id=child_id,
            kind="reports",
            center_id=affiliation.center_id,
            cls=affiliation.cls,
            page_size=DEFAULT_PAGE_SIZE,
            tz=DEFAULT_TZ,
        )
        print(f"Fetching reports via: {report_url}")
        reports = client.fetch_items(
            child_id=child_id,
            kind="reports",
            center_id=affiliation.center_id,
            cls=affiliation.cls,
            enrollment_id=affiliation.enrollment_id,
            page_size=DEFAULT_PAGE_SIZE,
            tz=DEFAULT_TZ,
        )
        save_reports(client.session, output_root, reports, media_index)

    if mode in ("all", "album"):
        album_url = build_api_preview_url(
            child_id=child_id,
            kind="albums",
            center_id=affiliation.center_id,
            cls=affiliation.cls,
            page_size=DEFAULT_PAGE_SIZE,
            tz=DEFAULT_TZ,
        )
        print(f"Fetching albums via: {album_url}")
        albums = client.fetch_items(
            child_id=child_id,
            kind="albums",
            center_id=affiliation.center_id,
            cls=affiliation.cls,
            enrollment_id=affiliation.enrollment_id,
            page_size=DEFAULT_PAGE_SIZE,
            tz=DEFAULT_TZ,
        )
        save_albums(client.session, output_root, albums, media_index)

    save_media_index(output_root, media_index)

    state["last_child_id"] = child_id
    state["last_enrollment_id"] = affiliation.enrollment_id
    state["last_mode"] = mode
    write_state(state)
    print("\nDone.")


if __name__ == "__main__":
    run()
