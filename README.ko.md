# step-to-glb

[English](README.md) · [中文说明](README.zh-CN.md)

![샘플 부품의 조립도: 번호 풍선이 다섯 가지 부품을 가리키고, 부품표에는 glb에 유지된 부품 이름이 나열되어 있으며, STEP 원본에서 rod라는 이름이 적힌 줄이 강조되어 있습니다](docs/step-to-glb.png)

STEP / STP CAD 파일을 glb로 변환하는 AI 코딩 에이전트용 스킬입니다. 모든 부품의 이름과 어셈블리 계층 구조를 그대로 유지하므로 Unity, Unreal, Blender, three.js, 디지털 트윈에서 부품 이름으로 모델을 다룰 수 있습니다. 변환이 끝나면 결과를 점검하고 보고합니다.

에이전트에게 "이 stp 파일을 glb로 변환해 줘"라고 말하면 다음을 수행합니다.

1. STEP 헤더를 읽습니다: 스키마(AP203 / AP214 / AP242), 색상 유무, 단위, 부품 수
2. [FreeCAD](https://www.freecad.org/)로 화면 없이(headless) 변환합니다. STEP에 색상이 있으면 [Mayo](https://github.com/fougue/mayo)를 사용합니다.
3. glb를 점검합니다: 이름이 있는 노드 수, 메시 수, 삼각형 수, 파일 크기, 실제 치수, 그리고 모든 CAD 면이 glb에 들어갔는지
4. 이름이 있는 부품 두 개로 어느 축이 위쪽인지 판단하고, 누워 있는 모델을 바로 세웁니다.
5. glb 옆에 부품 이름 트리를 기록하고, 요청하면 두 CAD 리비전의 부품 이름을 비교합니다.

## 요구 사항

- 사용자의 컴퓨터에서 명령을 실행할 수 있는 에이전트(예: Claude Code). 클라우드에서만 동작하는 채팅은 FreeCAD를 실행할 수 없습니다.
- **FreeCAD 1.x.** 그 밖에는 필요 없습니다. 스크립트는 Python 표준 라이브러리만 사용하며, 컴퓨터에 Python이 없으면 FreeCAD에 포함된 Python을 사용합니다. FreeCAD가 없으면 스킬이 설치 전에 먼저 물어봅니다.
- **Mayo**(선택)는 STEP의 색상을 유지합니다. Windows와 Linux만 지원하고 macOS 빌드는 없습니다. 따라서 Mac에서는 색상이 사라지며, 변환 시 그 사실을 알려 줍니다.

## 설치

[skills CLI](https://github.com/vercel-labs/skills)를 사용하는 방법:

```
npx skills add goodspeed2011/step-to-glb
```

또는 폴더를 에이전트의 skills 디렉터리에 복사합니다. Claude Code의 경우:

```
git clone https://github.com/goodspeed2011/step-to-glb
mkdir -p ~/.claude/skills
cp -R step-to-glb/skills/step-to-glb ~/.claude/skills/
```

Windows(PowerShell):

```
git clone https://github.com/goodspeed2011/step-to-glb
Copy-Item -Recurse step-to-glb\skills\step-to-glb "$env:USERPROFILE\.claude\skills\"
```

설치한 뒤 새 세션을 시작해야 에이전트가 스킬을 인식합니다.

## 사용법

평소 쓰는 말로 요청하면 됩니다.

- "`~/cad/machine.stp`를 Blender에서 쓸 glb로 변환해서 `~/models/`에 넣어 줘"
- "이 STEP 파일에 색상이 있어?"
- "변환한 모델이 누워 있어"
- "이 두 CAD 리비전 사이에 무엇이 바뀌었어?"
- "STEP 파일을 glb로 변환"

스크립트만 따로 사용할 수도 있습니다. 아래 표의 `s2g`는 `sh skills/step-to-glb/scripts/step2glb.sh`(macOS / Linux) 또는 `skills\step-to-glb\scripts\step2glb.cmd`(Windows)를 뜻합니다.

| 명령 | 기능 |
|---|---|
| `s2g doctor` | Python, FreeCAD, Mayo 상태를 보여 주고 `READY` 또는 `NOT READY`로 끝납니다 |
| `s2g check <file.stp \| 폴더 \| archive.zip>` | 약 1초 만에 STEP 헤더를 읽습니다 |
| `s2g convert <file.stp> --out <model.glb \| 폴더>` | 변환하고, 이름 트리를 기록하고, 점검 결과를 출력합니다 |
| `s2g inspect <model.glb> --tree 2 --expect A,B --locate A,B` | 임의의 glb를 점검합니다 |
| `s2g orient <model.glb> --up -z` | 지정한 축이 +Y가 되도록 루트 노드를 회전합니다 |
| `s2g compare <이전> <새것>` | 두 리비전의 부품 이름을 비교합니다(`.tree.txt` 또는 `.glb`) |
| `s2g tree <file.stp>` | 변환 없이 이름 트리만 기록합니다 |

메시 밀도, 색상, 방향, 그리고 headless FreeCAD의 함정은 [SKILL.md](skills/step-to-glb/SKILL.md)(영문)에 설명되어 있습니다. Unity로 가져올 때의 참고 사항은 [references/unity-import.md](skills/step-to-glb/references/unity-import.md)(영문)에 있습니다.

## 테스트한 환경

| 시스템 | FreeCAD | 비고 |
|---|---|---|
| Windows 11 | 1.1.1 | Mayo 0.10과 함께 사용. 85 MB 어셈블리 변환에 약 50초 |
| macOS 27, Apple Silicon | 1.1.4(Homebrew) | 185 MB 어셈블리 변환에 약 190초 |
| Linux | 아직 테스트하지 않음 | 설치 경로 탐색은 구현되어 있습니다. 제보를 환영합니다 |

시험해 볼 수 있는 공개 샘플(AP214, 색상 5가지, 0.4 MB): [`as1-oc-214.stp`](https://github.com/tpaviot/pythonocc-demos/blob/master/assets/models/as1-oc-214.stp). 이름이 있는 노드 28개, 메시 18개, 삼각형 7,300개가 나와야 합니다.

## 알려진 제한

- 색상을 유지하려면 Mayo가 필요한데, Mayo에는 macOS 빌드가 없습니다.
- `compare`는 같은 종류의 파일끼리(`.tree.txt` 두 개 또는 `.glb` 두 개) 비교하는 것이 좋습니다. 트리 파일은 CAD 면의 수를, glb는 메시가 생성된 면의 수를 세기 때문에, 섞어서 비교하면 바뀌지 않은 부품이 바뀐 것으로 나올 수 있습니다.
- FreeCAD가 메시를 만들지 못하는 CAD 면이 있으며, glTF로 쓸 때 이 면들은 빠집니다. `convert`는 문제가 있는 부품만 다른 설정으로 다시 메시화한 뒤, 그래도 빠진 면을 부품, 곡면 종류, 면적과 함께 보여 주고 `HEALTH: PROBLEMS`로 보고합니다. 면이 약 105,000개인 어셈블리에서 재시도로 58개 중 30개를 되살렸고, 28개는 여전히 빠졌습니다(가장 큰 것은 123 mm²). Mayo로 변환한 glb는 이 점검을 하지 않습니다.

## 개발

```
python3 -m unittest discover -s tests -v
```

테스트에는 FreeCAD가 필요 없으며, CI에서 Windows, macOS, Linux에 대해 각각 실행됩니다.

`.skill` 패키지(스킬 폴더의 zip) 만들기:

```
cd skills && zip -r ../step-to-glb.skill step-to-glb
```

## 라이선스

[MIT](LICENSE)
