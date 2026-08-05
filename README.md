# susjunyou.github.io

个人主页。内容和外观都由 **`data/site.yml`** 一个文件决定，`build.py` 把它渲染成
`index.html`（英文）和 `zh.html`（中文）。没有前端管理界面、没有构建工具链、没有
CDN 请求——GitHub Pages 直接托管生成好的 HTML。

## 改一处内容 → 更新主页

```bash
cd susjunyou.github.io
vim data/site.yml          # 1. 改内容或 theme 参数
python3 build.py --check   # 2. 体检：翻译覆盖、必填字段、对比度、体积
python3 build.py           # 3. 重新生成 index.html 和 zh.html
git add -A && git commit -m "update homepage" && git push   # 4. 上线
```

想边改边看：

```bash
python3 build.py --watch   # data/ 或 templates/ 一变就重建
python3 build.py --serve   # http://127.0.0.1:8000（相对路径、中英互跳都能验）
```

依赖只有 `PyYAML`、`Jinja2`（图片流水线额外需要 `Pillow`）：

```bash
python3 -m pip install PyYAML Jinja2 Pillow
```

## 加一篇论文

在 `data/site.yml` 的 `publications:` 里加一条，只有 `title / authors / venue /
year / kind` 是必填的：

```yaml
  - id: newpaper                       # 锚点 #pub-newpaper，同时用于查重
    title: "Some Title"                # 论文标题两页都保持英文
    authors: "Junyou Su*, He Zhu*, Guanhua Chen"   # 逗号分隔；* 表示共同一作
    venue: "ACL 2027"
    venue_long: "Annual Meeting of the ACL (Main Conference)"
    venue_long_zh: "计算语言学协会年会（主会）"
    year: 2027
    kind: main                         # main findings industry conference journal workshop preprint review
    links: {anthology: "https://…", code: "https://…"}
    bullets:                           # 每篇 2–3 条要点
      - "What is new."
    bullets_zh:
      - "新意在哪。"
```

作者名单里出现 `profile.name_variants`（`Junyou Su` / `苏军又`）的位置会自动加粗并加
下划线，`*` 会变成上标，共同一作的脚注也会自动出现——不用手写 markup。

只想留一行的旧论文：把 `bullets` / `bullets_zh` 整段删掉，其余字段不动，条目就只剩
标题 + 作者 + venue。在审的投稿写 `kind: review` + `venue: "Under review"`，右栏会
印成灰色斜体，和录用论文的强调色小型大写明显不同。

## 给学校 / 公司加 logo

`education`、`experience`、`projects` 里的任意一条都可以加 `logo:`，值是一个小写
短名：

```yaml
  - title: "Peking University"
    logo: pku            # 对应 assets/img/logo-pku.png
```

加一个新 logo 只有两步：把原图（PNG/JPG 都行，越大越好）放成
`assets/img/logo-src/<短名>.png`，然后

```bash
python3 build.py --assets   # 抠掉纯白底 → 按内容裁边 → 居中 → 64×64 透明 PNG
```

生成物是 `assets/img/logo-<短名>.png`，页面按 26px 显示、垫在一块浅色小方块上——
这些标志都是为白底设计的，直接放到深色页面上北大校徽只有 1.98:1 的对比度，所以两套
主题都用同一块浅底，颜色不做任何滤镜处理。`--check` 会在 `logo:` 写错名字或忘了跑
`--assets` 时直接报错，不让页面带着裂图上线。原图出处记在
`assets/img/logo-src/SOURCES.md`。

## `theme:` 能调什么

| 参数 | 作用 |
| --- | --- |
| `accent` | 唯一的颜色旋钮。浅色/深色两套色板都由它推导（保持色相，只动明度），`--check` 会断言两套的正文对比度都 ≥ 4.5:1 |
| `max_width` | 单列版心宽度，默认 `47rem` |
| `sections` | 章节的**顺序**、显隐（`show: false`）、中英标题、是否进导航（`nav: false`）。`id` 必须对应 `templates/sections/<id>.html.j2`，写错直接构建失败 |
| `dark_mode` | `auto`（跟随系统 + 右上角切换）/ `light` / `dark` |
| `default_lang` | 哪个语言用 `./`（另一个语言页得到显式文件名） |
| `group_by_year` | 论文是否按年份分组显示 |
| `show_cofirst_note` | 是否显示“* 共同一作”脚注 |
| `last_updated` | `auto` = `git log` 里 `data/site.yml` 最后一次提交的日期（不是构建时间，所以重复构建不会让仓库变脏）；也可以写死日期或留空 |
| `photo` / `photo_source` | 生成图的文件名前缀 / 原始大图 |

字号、行高、留白这类设计细节不做成参数，统一在 `assets/css/site.css` 里。

## 图片和图标

```bash
python3 build.py --assets
```

从 `assets/img/profile.jpeg` 重新生成：320/640 两档的 `jpg`+`webp`（去掉 EXIF，
方形裁切略偏上以对准脸部）、`favicon.ico`（16/32/48/64 四档真 ICO）、
`apple-touch-icon.png`、以及 1200×630 的 `og.jpg` 社交卡片。换头像就替换
`profile.jpeg` 再跑一次。同一条命令也会把 `assets/img/logo-src/` 里的机构标志
规格化成 `logo-<短名>.png`（见上一节）。

## `--check` 会拦住什么

- 必填字段缺失、`kind` 写错、`id` 重复、作者名单里没有自己
- `logo:` 写了不存在的短名（或忘了跑 `--assets`）
- 中文页缺少 `_zh` 翻译（列出具体字段路径）
- 非 https 链接；未知的 section id；渲染期异常
- 浅色/深色两套色板里正文、次要文字、强调色的对比度 < 4.5:1
- 第三方请求：任何会被浏览器自动抓取的外部资源（CDN 字体、脚本、图片）都算失败；
  正文里指向 arXiv/GitHub 的**超链接**不算
- 体积预算：HTML ≤ 40 KB、CSS ≤ 16 KB、JS ≤ 3 KB、单张图片 ≤ 60 KB
- 页面里出现 U+FFFD（编码坏掉的信号）

## 目录

```
data/site.yml          唯一数据源（内容 + theme + 界面文案）
build.py               生成器：读 YAML → 校验 → 渲染 → 写 HTML
templates/base.html.j2 页面外壳（head/meta/头部/导航/页脚）
templates/page.html.j2 按 theme.sections 顺序拼装
templates/sections/    每个章节一个模板；新增章节 = 新增一个文件 + sections 里加一行
templates/macros/      论文条目、日期列表等可复用片段
assets/css/site.css    手写样式；颜色走 CSS 变量，由 build.py 注入
assets/js/site.js      深浅色切换（18 行，无依赖）
assets/img/logo-src/   机构标志原图（输入），出处见其中的 SOURCES.md
index.html  zh.html    生成物，不要手改
```

`.nojekyll` 让 GitHub Pages 跳过 Jekyll（否则 Liquid 会去解析模板里的 `{{ }}`）。
