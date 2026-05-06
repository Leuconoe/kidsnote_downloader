# Kidsnote Downloader

자녀의 키즈노트 `알림장(Report)`과 `앨범(Album)`을 로컬에 백업하는 스크립트입니다.

## 주요 변경점

- 실행 인자 없이 동작합니다.
- 스크립트가 직접 로그인하고 API 메타데이터(자녀/소속)를 조회합니다.
- 조회 시 `page_size=500`을 사용하고, `next` 페이지가 있으면 끝까지 따라갑니다.

## 요구사항

- Python 3.10+

## 설치

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

## 실행

```bash
python3 kidsnote_downloader.py
```

## 기본 실행 흐름

1. 아이디/비밀번호 입력 (저장값이 있으면 스킵)
2. 자녀 선택 (1명 초과 시)
3. 소속 선택 (재원 소속 또는 추억보기)
4. 다운로드 대상 선택 (`report`, `album`, `all`)

## `.env`로 입력 단계 스킵

값이 채워져 있으면 해당 입력 단계를 자동 스킵합니다.

- `KIDSNOTE_USERNAME`, `KIDSNOTE_PASSWORD`: 로그인 입력 스킵
- `KIDSNOTE_CHILD_ID` 또는 `KIDSNOTE_CHILD_NAME`: 자녀 선택 스킵
- `KIDSNOTE_AFFILIATION=memories`: 추억보기 강제 선택
- `KIDSNOTE_ENROLLMENT_ID`: 소속 직접 지정
- `KIDSNOTE_CENTER_ID` + `KIDSNOTE_CLASS_ID`: 소속 ID로 지정
- `KIDSNOTE_CENTER_NAME` + `KIDSNOTE_CLASS_NAME`: 소속 이름으로 지정
- `KIDSNOTE_DOWNLOAD_MODE`: `all`, `report`, `album` (`both`, `reports`, `albums`도 허용)
- `KIDSNOTE_STORAGE_PATH`: 저장 루트 경로

적용 우선순위:

`환경 변수 > .env > .kidsnote_state.json`

## 출력 경로

- 기본 루트: `downloads/<child-name>/`
- 알림장: `downloads/<child-name>/Report/Report-YYYY-MM/YYYY-MM-DD/`
- 앨범: `downloads/<child-name>/Album/Album-YYYY-MM/YYYY-MM-DD/`

## 상태 파일

- `.kidsnote_state.json`에 마지막 선택값과 자격증명을 저장합니다.
- 가능한 환경에서는 파일 권한을 `600`으로 설정합니다.

## 주의사항

- `sample.env`는 자동 적용되지 않는 템플릿입니다. 실제 값은 `.env` 또는 셸 환경 변수에 넣어야 적용됩니다.
- 계정 정보가 포함되므로 `.env`, `.kidsnote_state.json`은 버전관리에서 제외하세요.
