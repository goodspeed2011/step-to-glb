# step-to-glb

[English](README.md) · [한국어](README.ko.md)

![样件的装配图：编号气泡指向五种零件，零件表列出 glb 里保留下来的零件名，STEP 源文件里写着 rod 这个名字的那一行被标了出来](docs/step-to-glb.png)

一个给 AI 编程助手用的 skill：把 STEP / STP 格式的 CAD 文件转成 glb，保留每个零件的名字和装配层级。这样在 Unity、Unreal、Blender、three.js 或数字孪生项目里，可以按零件名找到零件、写脚本。转完会自动体检并汇报结果。

对助手说一句「把这个 stp 转成 glb」，它会：

1. 读 STEP 文件头：标准版本（AP203 / AP214 / AP242）、有没有颜色、单位、零件数；
2. 用 [FreeCAD](https://www.freecad.org/) 无界面转换；STEP 带颜色时改用 [Mayo](https://github.com/fougue/mayo)；
3. 检查 glb：有名字的节点数、网格数、三角形数、文件大小、实际尺寸，以及每个 CAD 面是否都进了 glb；
4. 用两个有名字的零件判断哪个轴朝上，把躺倒的模型扶正；
5. 在 glb 旁边写一份零件名树；需要时对比两版 CAD 的零件名。

## 需要什么

- 能在你自己电脑上执行命令的助手，例如 Claude Code。只在云端运行的聊天窗口不行，那里没有 FreeCAD。
- **FreeCAD 1.x**，别的都不用装：脚本只用 Python 标准库，电脑上没有 Python 时会用 FreeCAD 自带的那个。没装 FreeCAD 时，skill 会先问你再安装。
- **Mayo**（可选）用来保住 STEP 里的颜色。只有 Windows 和 Linux 版，没有 macOS 版，所以在 Mac 上颜色会丢，转换时会提示。

## 安装

用 [skills 命令行工具](https://github.com/vercel-labs/skills)：

```
npx skills add goodspeed2011/step-to-glb
```

或者把文件夹复制到助手的 skills 目录。以 Claude Code 为例：

```
git clone https://github.com/goodspeed2011/step-to-glb
mkdir -p ~/.claude/skills
cp -R step-to-glb/skills/step-to-glb ~/.claude/skills/
```

Windows（PowerShell）：

```
git clone https://github.com/goodspeed2011/step-to-glb
Copy-Item -Recurse step-to-glb\skills\step-to-glb "$env:USERPROFILE\.claude\skills\"
```

装完新开一个会话，助手才会读到这个 skill。

## 用法

直接用平常的话说：

- 「把 `~/cad/machine.stp` 转成 glb，放到 `~/models/`，我要拿到 Blender 里用」
- 「这个 STEP 有颜色吗？」
- 「转出来的模型是躺着的」
- 「这两版 CAD 之间改了什么？」

脚本也可以单独使用。下表里的 `s2g` 代表 `sh skills/step-to-glb/scripts/step2glb.sh`（macOS / Linux）或 `skills\step-to-glb\scripts\step2glb.cmd`（Windows）：

| 命令 | 作用 |
|---|---|
| `s2g doctor` | 列出 Python、FreeCAD、Mayo 的情况，最后一行是 `READY` 或 `NOT READY` |
| `s2g check <file.stp \| 文件夹 \| archive.zip>` | 约一秒读完 STEP 文件头 |
| `s2g convert <file.stp> --out <model.glb \| 文件夹>` | 转换，写零件名树，输出体检报告 |
| `s2g inspect <model.glb> --tree 2 --expect A,B --locate A,B` | 对任意 glb 做体检 |
| `s2g orient <model.glb> --up -z` | 旋转根节点，让指定的轴变成 +Y |
| `s2g compare <旧> <新>` | 对比两版的零件名（`.tree.txt` 或 `.glb`） |
| `s2g tree <file.stp>` | 只写零件名树，不转换 |

网格密度、颜色、朝向，以及无界面 FreeCAD 的各种坑，见 [SKILL.md](skills/step-to-glb/SKILL.md)；导入 Unity 的注意事项见 [references/unity-import.md](skills/step-to-glb/references/unity-import.md)。

## 测试过的环境

| 系统 | FreeCAD | 说明 |
|---|---|---|
| Windows 11 | 1.1.1 | 配合 Mayo 0.10；85 MB 的装配体约 50 秒转完 |
| macOS 27，Apple Silicon | 1.1.4（Homebrew） | 185 MB 的装配体约 190 秒转完 |
| Linux | 还没试过 | 查找路径已写好，欢迎反馈 |

可以用这个公开样件试一下（AP214，5 种颜色，0.4 MB）：[`as1-oc-214.stp`](https://github.com/tpaviot/pythonocc-demos/blob/master/assets/models/as1-oc-214.stp)。结果应该是 28 个有名字的节点、18 个网格、7,300 个三角形。

## 已知限制

- 保留颜色要靠 Mayo，而 Mayo 没有 macOS 版。
- `compare` 最好拿同一类文件来比（两个 `.tree.txt`，或两个 `.glb`）。树文件数的是 CAD 面数，glb 数的是生成了网格的面数，混着比可能把没变的零件报成有变化。
- 有些 CAD 面 FreeCAD 生成不了网格，glTF 写出时会把它们漏掉。`convert` 会对出问题的零件换参数重新网格化，再列出仍然缺的面（零件、曲面类型、面积），并报 `HEALTH: PROBLEMS`。在一个约 105,000 个面的装配体上，重试救回了 58 个里的 30 个，剩下 28 个仍然缺失，最大的一个 123 mm²。用 Mayo 转出的 glb 不做这项检查。

## 开发

```
python3 -m unittest discover -s tests -v
```

测试不需要 FreeCAD，CI 会在 Windows、macOS、Linux 上各跑一遍。

打包成 `.skill` 文件（就是 skill 文件夹的 zip）：

```
cd skills && zip -r ../step-to-glb.skill step-to-glb
```

## 许可证

[MIT](LICENSE)
