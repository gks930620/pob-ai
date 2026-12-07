# PoB Bridge — Claude가 Path of Building을 직접 다루게 하기

Claude가 Path of Building(PoE1)의 실제 계산 엔진을 돌려서 빌드를 읽고, 고치고, 실험하고, 제안합니다.

- API 키나 추가 요금이 없습니다. 본인이 이미 쓰는 Claude(Claude Code 또는 Claude Desktop)에 도구로 붙습니다.
- 계산은 전부 내 PC에서 PoB 코드로 합니다.

## 필요한 것

- Windows 10/11 (64비트)
- [Python 3.10 이상](https://www.python.org/downloads/) (64비트)
- [Git for Windows](https://git-scm.com/download/win)
- Claude 구독 + Claude Code 또는 Claude Desktop 앱
- 디스크 여유 공간 약 1.5GB

Path of Building 프로그램은 따로 설치하지 않아도 됩니다. 설치하면 그 프로그램에서 저장한 빌드를 바로 불러올 수 있습니다.

## 설치

```
git clone https://github.com/gks930620/pob-ai.git
cd pob-ai
python install.py
```

`install.py`가 하는 일:

1. PoB 소스(v2.69.0)를 `pob/` 폴더에 내려받습니다.
2. 엔진이 켜지는지 테스트 빌드로 확인합니다.
3. Claude Code에 `pob` 도구를 등록합니다.

Claude Desktop 앱에서 쓰려면 `python install.py --desktop`으로 실행합니다.

설치 후 Claude를 완전히 껐다 켜세요.

## 사용

Claude에게 그냥 말하면 됩니다.

- `https://pobb.in/xxxx 이 빌드 불러와서 문제점 알려줘`
- `내 계정 Name#1234 의 캐릭터 OOO 가져와줘` (공식 사이트 프로필과 캐릭터 탭이 공개여야 합니다)
- `6포인트 안에서 DPS 제일 오르는 패시브 찾아줘`
- `서포트 젬 뭘로 바꾸면 좋을지 전부 계산해봐`
- `방어형으로 한 버전, 공격형으로 한 버전 만들어서 저장해줘`

Claude가 저장한 빌드는 PoB의 Builds 폴더(없으면 `builds/`)에 XML로 들어가고, PoB에서 그대로 열립니다. 공유 코드로 받을 수도 있습니다.

## Claude가 할 수 있는 것

| 분류 | 내용 |
|---|---|
| 불러오기 | 공유 링크(pobb.in, pastebin, poe.ninja, maxroll 등), 공유 코드, XML 파일, 공식 사이트 캐릭터, 빈 새 빌드 |
| 보기 | 스탯, 스킬, 아이템, 트리, 설정, 계산 근거, 미니언 스탯 |
| 실험 | 패시브·서포트 젬·장비별 이득 순위, 아이템 교체 효과, 상태 저장 후 비교·되돌리기 |
| 패시브 | 찍기/빼기, 마스터리, 클래스·전직, 트리 URL, 트리 여러 개 관리, 최신 버전으로 변환 |
| 스킬 | 그룹과 젬 추가·교체·삭제, 메인 스킬, 스킬 세트 |
| 아이템 | 장착·해제, 주얼, 플라스크, 유니크·베이스·레어 템플릿 검색, 아이템 세트 |
| 기타 | 설정 옵션, 레벨, 노트, 저장, 공유 코드 내보내기 |

## 한계

- Windows 전용입니다.
- PoB 창을 실시간으로 같이 보지는 못합니다. 파일이나 코드로 주고받습니다.
- Claude가 제안한 장비가 실제로 구할 수 있는지, 얼마인지는 확인하지 못합니다.
- PoE1 전용입니다.

## 수동 등록

자동 등록이 안 되면 직접 추가합니다.

Claude Code:

```
claude mcp add --scope user pob -- python -X utf8 C:\경로\pob_ai\bridge\server.py
```

Claude Desktop (`%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "pob": { "command": "python", "args": ["-X", "utf8", "C:\\경로\\pob_ai\\bridge\\server.py"] }
  }
}
```

## 라이선스 안내

Path of Building Community는 MIT 라이선스의 별도 프로젝트이며, 이 저장소에 포함하지 않고 설치할 때 공식 저장소에서 내려받습니다.
