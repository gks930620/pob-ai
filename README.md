# PoB Bridge — Claude가 Path of Building을 직접 다루게 하기

Claude가 Path of Building(PoE1)의 실제 계산 엔진을 돌려서 빌드를 읽고, 고치고, 실험하고, 제안합니다.

- API 키나 추가 요금이 없습니다. 본인이 이미 쓰는 Claude(Claude Code 또는 Claude Desktop)에 도구로 붙습니다.
- 계산은 전부 내 PC에서 PoB 코드로 합니다.

## 설치 (일반 사용자)

1. [PoB-Claude.zip](https://github.com/gks930620/pob-ai/releases/latest/download/PoB-Claude.zip)을 받습니다. (항상 최신 버전)
2. 압축을 원하는 곳에 풉니다.
3. 폴더 안의 `실행.bat`을 더블클릭합니다.

처음 쓰는 사람을 위한 안내(Claude Code 설치·로그인 포함)는 ZIP 안의 [사용법.txt](사용법.txt)에 있습니다.

ZIP 하나에 Path of Building과 실행에 필요한 것이 모두 들어 있어 Python, Git, PoB를 따로 설치하지 않습니다. 처음 실행할 때 한글 사전을 만드느라 잠깐 기다리고(인터넷 필요), 바탕화면에 `Path of Building (Claude)` 아이콘이 생깁니다. 다음부터는 그 아이콘으로 켭니다.

필요한 것: Windows 10/11 (64비트), 디스크 약 1GB, 그리고 PoB 창 안의 Claude 입력창을 쓰려면 Claude 구독과 [Claude Code](https://claude.com/claude-code) 설치·로그인.

### 업데이트

ZIP을 다시 받지 않습니다. 새 PoB 버전(새 리그)이나 이 프로그램의 새 버전이 나오면 실행할 때 "업데이트할까요?"라고 묻고, 바뀐 파일만 내려받습니다(공식 PoB의 업데이트와 같은 방식). 직접 하려면 PoB 창을 닫고 `업데이트.bat`을 더블클릭합니다.

### Claude Code / Claude Desktop 창에서도 쓰려면

`설치.bat`을 더블클릭하면 Claude Code에 `pob` 도구가 등록됩니다. Claude Desktop 앱은 `설치.bat --desktop`입니다. 등록 후 Claude를 완전히 껐다 켜세요.

## 설치 (개발자, 소스에서)

Python 3.10 이상(64비트)과 Git이 필요합니다.

```
git clone https://github.com/gks930620/pob-ai.git
cd pob-ai
python install.py
```

`install.py`는 PoB 소스를 `pob/`에 내려받고, 테스트 빌드로 엔진을 확인하고, Claude Code에 `pob` 도구를 등록하고, 바탕화면 아이콘을 만듭니다. 배포는 `VERSION` 파일의 숫자를 올리고 같은 이름의 태그(`v1.0.1` 등)를 push하면 GitHub이 ZIP을 만들어 Releases에 올립니다(`.github/workflows/release.yml`). 직접 만들어 보려면 `python make_release.py`(`dist/`에 생성).

## 사용

Claude에게 그냥 말하면 됩니다.

- `https://pobb.in/xxxx 이 빌드 불러와서 문제점 알려줘`
- `내 계정 Name#1234 의 캐릭터 OOO 가져와줘` (공식 사이트 프로필과 캐릭터 탭이 공개여야 합니다)
- `6포인트 안에서 DPS 제일 오르는 패시브 찾아줘`
- `서포트 젬 뭘로 바꾸면 좋을지 전부 계산해봐`
- `방어형으로 한 버전, 공격형으로 한 버전 만들어서 저장해줘`

### PoB 창에서 같이 보기

바탕화면의 `Path of Building (Claude)` 아이콘을 더블클릭하거나, Claude에게 `PoB 창 열어줘`라고 하면 Path of Building 창이 열립니다. 이 창이 열려 있는 동안에는 Claude가 화면에 보이는 빌드를 직접 읽고 고치며, 바뀐 내용이 바로 보입니다. 내가 PoB에서 직접 바꾼 것도 Claude가 바로 봅니다. 창에 저장 안 한 변경이 있으면 Claude는 다른 빌드로 덮어쓰지 않습니다.

### PoB 창 안에서 Claude에게 묻기

창 오른쪽 위의 `Claude (F2)` 버튼이나 F2 키를 누르면 오른쪽에 입력창이 열립니다. 질문을 보내면 이 PC에 설치된 Claude Code가 답하며(본인 구독 사용), 화면의 빌드를 바로 고칩니다. PoB 창이 앞에 있을 때만 질문을 가져갑니다.

### 한글 / 영어 전환

오른쪽 위 `한글` 버튼을 누르면 화면 문구, 아이템·젬·패시브 이름, 아이템 옵션이 한글로 바뀌고, `English`를 누르면 돌아옵니다. 처음 실행할 때 한글 글자판과 사전을 이 PC에서 한 번 만듭니다(인터넷 필요, 사전은 게임 공식 한글 데이터를 내려받아 만들며 저장소에는 들어 있지 않습니다). 젬 설명, 설정 탭, 계산 탭까지 번역되며, 게임 용어는 공식 한글 표기를 따릅니다. PoB 자체 화면 문구는 공식 번역이 없어 직접 번역했습니다. 일부 조합 문구는 영어로 남습니다.

### 가격과 현재 리그

- `이 빌드 장비 다 사면 얼마야?`, `카옴의 심장 시세 알려줘` — 공식 거래소의 현재 리그 최저 호가를 조회합니다. 기본은 한국 서버(카카오)이고 "글로벌 서버로"라고 하면 바꿉니다. 로그인은 쓰지 않습니다. 사이트 제한을 지키느라 조회 한 번에 몇 초 걸립니다.
- `이 빌드 지금 리그에서 쓸 수 있어?` — 단종되거나 옛 버전 스탯인 고유 아이템, 레거시 젬, 옛 패시브 트리, 지금은 나올 수 없는 수치의 희귀 아이템을 찾아 줍니다.
- 새 리그가 열려 PoB가 업데이트되면 실행할 때 업데이트할지 묻습니다. `업데이트.bat`으로 직접 해도 됩니다.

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
| 지식 | 아이템 옵션(접두·접미 등급) 검색, poedb 페이지 조회, 현재 리그·PoB 버전 확인, 빌드 유효성 검사 |
| 가격 | 공식 거래소(한국/글로벌) 아이템 호가, 화폐 시세 |

## 한계

- Windows 전용입니다.
- 가격은 판매자가 부른 값이며 실제 거래가와 다를 수 있습니다. 희귀 아이템 검사는 현재 가능한 최고 수치를 넘는 경우만 잡습니다.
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

Path of Building Community는 MIT 라이선스의 별도 프로젝트입니다. 이 저장소의 소스에는 들어 있지 않고, 배포용 ZIP에는 수정 없이 라이선스 파일(`pob/LICENSE.md`)과 함께 들어 있습니다. ZIP에 든 Python은 python.org의 공식 embeddable 패키지입니다(`python/LICENSE.txt`).
