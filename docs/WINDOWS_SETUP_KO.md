# Windows 원클릭 설치

[English](WINDOWS_SETUP.md) · [VCPN Windows x64 설치기](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/VCPN-0.1.0a13.dev20-Windows-x64-Setup.exe)

1. Windows 10 또는 11 x64에서 설치 파일을 내려받아 두 번 누릅니다. 내려받은 파일은 릴리스의 `SHA256SUMS`로 확인할 수 있습니다.
2. 현재 Windows 사용자에게 설치되고 배송비 데모가 자동 실행됩니다. `Both checks passed (2/2)`가 표시되면 완료입니다. Python이 동봉돼 있어 기존 Python 설치, 관리자 권한, GPU, API 키가 필요 없습니다. 설치와 데모는 오프라인에서 실행됩니다.
3. 이미 쓰는 코딩 도구가 있다면 **Codex 연결** 또는 **Claude Code 연결**을 선택하세요. 고른 도구의 프로필에만 훅을 등록합니다. Codex는 CLI가 `PATH`에 있어야 합니다. Claude Code 사용자 지정 프로필은 해당 `CLAUDE_CONFIG_DIR`로 설치기를 시작하세요. 다른 VCPN 설치본이 해당 프로필에 연결된 경우 원래 설치본에서 먼저 연결을 제거해야 합니다.
4. 에이전트를 다시 엽니다. Codex에서는 `/hooks`에서 훅을 확인하세요. 작업 사본에서 `VCPN 등록 승인: 기존 공개 인터페이스 유지`를 보내 프로젝트를 등록할 수 있습니다. 설치기는 훅 승인이나 로컬 테스트 실행 권한을 대신 부여하지 않습니다.

같은 설치 파일을 다시 열어 **제거**를 누르면 이 설치에서 관리한 연결을 원복하고 프로그램 파일을 제거합니다. 연결할 때 사용한 에이전트 프로필을 사용하세요. 작업 파일과 메모·스냅샷은 보존합니다. 설치 파일이 바뀌었거나 연결 원복에 실패하면 해당 설치를 보존하고 사유를 표시합니다. 설치기는 `PATH`를 수정하거나 에이전트, Node.js, Hyper-V를 설치하지 않습니다. 설치기에 코드 서명이 없어 Windows에서 게시자 경고가 표시될 수 있습니다.

터미널에서는 `%LOCALAPPDATA%\VCPN`의 버전 폴더에 설치된 `vcpn.cmd`를 사용할 수 있습니다. Hyper-V 같은 선택 기능과 별도 Python 환경은 휠 설치 경로를 사용하세요. JS/TS 구조 검사에는 Node.js 20 이상이 필요합니다.
