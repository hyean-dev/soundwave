# soundwave

foobar2000 스타일의 윈도우 음악 플레이어. Wave PDF의 짝.

## 설치 (처음 한 번)

`install.bat` 실행 → 최신 릴리스를 내려받아 `%LOCALAPPDATA%\Programs\soundwave`에 설치하고 바탕화면·시작 메뉴 바로가기를 만든다.
(PowerShell 한 줄로도 가능: `irm https://raw.githubusercontent.com/hyean-dev/soundwave/main/install.ps1 | iex`)

- 설정·재생목록·라이브러리: `%APPDATA%\soundwave` (예전 soundbox 것을 처음 켤 때 이어받음)
- 서명이 없어 처음 실행 때 "Windows의 PC 보호"가 뜨면 "추가 정보 → 실행"

## 업데이트 (자동)

1. 코드를 고치고 `soundwave/config.py`의 `APP_VERSION`을 올리고 `CHANGELOG.md` 맨 위에 절을 추가
2. main에 커밋·푸시 (태그는 필요 없음)
3. GitHub Actions가 "그 버전의 릴리스가 아직 없으면" 윈도우에서 exe를 빌드하고, 자체 시험(`--selftest`)을 통과하면 `v버전` 릴리스에 `soundwave-win64.zip`을 올림 (약 5~10분). 버전을 안 올린 커밋은 빌드하지 않음
4. 앱은 켤 때(그리고 6시간마다) 새 릴리스를 확인해 받아 두고, **종료하거나 다음에 켤 때** 적용
   - 바로 적용: 도움말 › 업데이트 적용하고 다시 시작
   - 끄기: 환경설정 › 일반 › 자동 업데이트

되돌리기: 이전 태그의 릴리스 zip을 받아 설치 폴더에 덮어쓰기(또는 그 버전보다 높은 번호로 되돌린 코드를 다시 릴리스).

## 기능

| 영역 | 내용 |
|---|---|
| 재생 | FLAC·MP3·AAC/ALAC·Opus·Vorbis·WAV·AIFF·WMA·APE·WavPack·DSD 등 (FFmpeg 디코딩) |
| 고음질 출력 | WASAPI 독점 모드, 끊김 없는 재생(gapless), 리플레이게인(트랙/앨범·프리앰프·클리핑 방지) |
| 재생목록 | 탭 여러 개, 컬럼 정렬·숨기기, 끌어 놓기로 순서 변경, 검색 필터, 재생 대기열, M3U/M3U8 |
| 라이브러리 | 음악 폴더 스캔(바뀐 파일만), 아티스트/앨범/장르/연도/폴더 트리, 검색 |
| 태그 | 여러 곡 한꺼번에 편집, 리플레이게인·음질 정보 보기, 앨범아트 표시 |
| 가사 | 파일 태그·.lrc·LRCLIB(온라인), 시간 맞춰 강조·자동 넘김, 줄 클릭으로 이동 |
| 기타 | 재생 순서 5종, 현재 곡 후 정지, 트레이, 알림, 항상 위, 자동 업데이트(툴바 버튼) |

## 단축키 (환경설정 › 단축키에서 변경, F1로 전체 목록)

| 동작 | 앱 안에서 | 전역 (어디서나) |
|---|---|---|
| 재생 / 일시정지 | Space | Ctrl+Alt+Space |
| 정지 | Ctrl+Shift+Space | Ctrl+Alt+End |
| 다음 / 이전 곡 | Ctrl+→ / Ctrl+← | Ctrl+Alt+→ / Ctrl+Alt+← |
| 5초 앞 / 뒤 | Shift+→ / Shift+← | Ctrl+Alt+Shift+→ / ← |
| 볼륨 올리기 / 내리기 | Ctrl+↑ / Ctrl+↓ | Ctrl+Alt+↑ / ↓ |
| 음소거 | Ctrl+M | Ctrl+Alt+M |
| 재생 순서 바꾸기 | Ctrl+R | Ctrl+Alt+R |
| 창 보이기 / 숨기기 | | Ctrl+Alt+B |
| 현재 곡 후 정지 / 무작위 곡 / 대기열에 추가 | Ctrl+Shift+E / Ctrl+Shift+R / Ctrl+Q | |
| 재생 중인 곡으로 이동 | Ctrl+J | |
| 파일 열기 / 폴더 추가 | Ctrl+O / Ctrl+Shift+O | |
| 새 재생목록 / 닫기 / 이름 바꾸기 | Ctrl+N / Ctrl+W / F2 | |
| 재생목록 찾기 / 라이브러리 찾기 | Ctrl+F / Ctrl+L | |
| 태그 편집 / 삭제 / 선택만 남기기 | Alt+Enter / Del / Ctrl+Del | |
| 라이브러리 패널 / 가사 창 / 다시 스캔 / 항상 위 | Ctrl+B / Ctrl+Shift+L / F5 / Ctrl+Shift+T | |
| 환경설정 / 단축키 목록 | Ctrl+P / F1 | |
| 곡의 10~90% 지점 / 처음 | 1~9 / 0 | |
| 미디어 키 ⏯ ⏭ ⏮ ⏹ | | 켜짐 (끌 수 있음) |

## 구성

- 화면: PySide6(Qt) / 디코딩: PyAV(FFmpeg) / 출력: sounddevice(PortAudio, WASAPI) / 태그: mutagen
- 빌드: PyInstaller(onedir), GitHub Actions `windows-latest`
- 코드: `soundwave/` — `audio.py` 엔진, `mainwindow.py` 화면, `playlist.py`, `library*.py`, `tags.py`, `hotkeys.py`, `updater.py`
- 아이콘 원본: `assets/make_icon.py`
