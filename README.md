# Sungrak Resources Downloader (圣乐资源下载器)

用于爬取圣乐教会资源网站的目录结构，不下载实际文件内容。支持渐进式爬取，**边扫描边创建本地目录结构**。

## 功能特点

- 递归爬取目录结构（可配置深度）
- 识别文件夹和文件
- 提取文件大小信息
- 输出为 JSON 格式的目录树
- 支持调试模式
- **渐进式爬取**：可以逐个文件夹扫描，避免出错时重新扫描全部
- **边扫描边创建**：扫描过程中同步创建本地目录结构，无需等待全部完成
- **增量更新**：重新运行时不会删除已有内容，只添加新内容
- **智能合并**：自动合并新旧目录结构，保留已有数据

## 安装

```bash
pip install -r requirements.txt
playwright install chromium
```

## 配置

编辑 `crawler_config.json`:

```json
{
  "base_url": "https://download.yblhdf.com/0:/",
  "max_depth": 2,           // 爬取深度：0=根目录, 1=一级, 2=二级
  "headless": false,        // 是否无头模式
  "output_file": "directory_structure.json",
  "debug": true,
  // ===== 渐进式爬取配置 =====
  "folder_whitelist": [],   // 只扫描指定文件夹（为空则扫描所有）
  "max_root_folders": null, // 最多扫描的根文件夹数量（null表示无限制）
  "resume_from": null,      // 从指定文件夹名开始恢复（null表示从头开始）
  "save_progress": true,    // 每扫描一个文件夹就保存一次
  "progress_file": ".crawler_progress.json",
  // ===== 本地目录创建配置 =====
  "create_local_structure": true,  // 是否同步创建本地目录结构
  "local_root_dir": "根目录",      // 本地根目录名称
  "skip_existing_files": true      // 跳过已存在的文件（不覆盖）
}
```

## 使用方式

### 基本使用（推荐）

```bash
python crawler.py
```

默认会：
1. 爬取网站目录结构
2. 边扫描边创建本地目录（`根目录/` 文件夹）
3. 跳过已存在的文件
4. 自动保存进度到 `directory_structure.json`

### 只扫描指定文件夹

修改配置：
```json
{
  "folder_whitelist": ["00.2026年01月04日-圣乐教会-主日信息", "01.主日讲道_金箕东牧师、金圣显牧师"]
}
```

### 限制扫描数量（扫描前N个文件夹）

修改配置：
```json
{
  "max_root_folders": 2
}
```

### 从指定文件夹恢复扫描

修改配置：
```json
{
  "resume_from": "01.主日讲道_金箕东牧师、金圣显牧师"
}
```

### 禁用本地目录创建

修改配置：
```json
{
  "create_local_structure": false
}
```

## 输出格式

```json
{
  "name": "根目录",
  "type": "folder",
  "url": "https://...",
  "children": [
    {
      "name": "子文件夹",
      "type": "folder",
      "children": [
        {
          "name": "文件.mp4",
          "type": "file",
          "size": "100MB"
        }
      ]
    },
    {
      "name": "跳过的文件夹",
      "type": "folder",
      "skipped": true,
      "reason": "not_in_whitelist",
      "children": []
    }
  ]
}
```

## 项目结构

```
sungrak_resources_downloader_all/
├── crawler.py              # 主程序（爬取 + 创建本地目录）
├── crawler_config.json     # 配置文件
├── requirements.txt        # 依赖
├── README.md              # 说明文档
├── directory_structure.json # 输出结果（自动合并）
├── .crawler_progress.json  # 进度文件（自动保存）
└── 根目录/                 # 本地目录结构（自动创建）
    ├── 00.2026年01月11日-圣乐教会-主日信息/
    │   ├── KT.docx
    │   ├── 109【影视】.mp4
    │   └── ...
    └── ...
```

## 渐进式扫描示例

假设网站有10个根文件夹，你想逐个扫描验证：

**步骤1**：只扫描第1个文件夹
```json
{"max_root_folders": 1}
```

**步骤2**：验证无误后，从第2个文件夹开始继续
```json
{"resume_from": "第二个文件夹的名字"}
```

这样可以避免扫描全部后发现错误需要重新开始。

## 增量更新说明

重新运行脚本时：
- 不会删除 `根目录/` 及其子文件夹
- 不会删除 `directory_structure.json`
- 新扫描的内容会追加到现有结构中
- 已存在的文件会被跳过（不会覆盖）
- 如果之前某个文件夹扫描为空，重新扫描会更新其内容
