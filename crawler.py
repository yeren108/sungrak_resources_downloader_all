#!/usr/bin/env python3
"""
目录结构爬取器
爬取 goindex-theme-acrou 类型网站的目录结构（一级和二级）
边扫描边创建本地目录结构，不删除已有内容，只新增
"""

import asyncio
import json
from pathlib import Path
from typing import List, Dict, Optional, Set
from playwright.async_api import async_playwright


# ==================== 配置 ====================
CONFIG_FILE = Path("crawler_config.json")

# 默认配置
DEFAULT_CONFIG = {
    "base_url": "https://download.yblhdf.com/0:/",
    "max_depth": 2,           # 爬取深度：0=根目录, 1=一级子目录, 2=二级子目录
    "headless": False,        # 是否无头模式
    "output_file": "directory_structure.json",
    "debug": True,
    # ===== 渐进式爬取配置 =====
    "folder_whitelist": [],   # 文件夹白名单：只扫描指定的文件夹（为空则扫描所有）
    "max_root_folders": None,  # 最多扫描的根文件夹数量（None表示无限制）
    "resume_from": None,      # 从指定文件夹名开始恢复扫描（None表示从头开始）
    "save_progress": True,    # 是否每扫描一个文件夹就保存一次
    "progress_file": ".crawler_progress.json",  # 进度文件路径
    # ===== 本地目录创建配置 =====
    "create_local_structure": True,  # 是否同步创建本地目录结构
    "local_root_dir": "根目录",      # 本地根目录名称
    "skip_existing_files": True      # 跳过已存在的文件（不覆盖）
}


def load_config() -> Dict:
    """加载配置文件"""
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            config = json.load(f)
            # 合并默认配置
            for key, value in DEFAULT_CONFIG.items():
                if key not in config:
                    config[key] = value
            return config
    return DEFAULT_CONFIG.copy()


def load_existing_structure(output_file: str) -> Optional[Dict]:
    """加载已存在的目录结构"""
    output_path = Path(output_file)
    if output_path.exists():
        try:
            with open(output_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            pass
    return None


def merge_structure(existing: Dict, new: Dict) -> Dict:
    """合并新旧目录结构，新内容追加到现有结构中"""
    if not existing:
        return new

    # 使用字典按名称索引，方便查找和合并
    existing_children = {child['name']: child for child in existing.get('children', [])}
    new_children = {child['name']: child for child in new.get('children', [])}

    # 合并子项
    for name, new_child in new_children.items():
        if name in existing_children:
            existing_child = existing_children[name]
            # 如果都是文件夹，递归合并
            if (existing_child.get('type') == 'folder' and
                new_child.get('type') == 'folder' and
                'children' in existing_child and 'children' in new_child):
                existing_children[name] = merge_structure(existing_child, new_child)
            # 如果新子项有内容而旧的是空的，更新
            elif (existing_child.get('type') == 'folder' and
                  new_child.get('type') == 'folder' and
                  not existing_child.get('children') and
                  new_child.get('children')):
                existing_children[name] = new_child
        else:
            # 新增的项
            existing_children[name] = new_child

    # 更新根节点的 URL（保持最新的）
    result = existing.copy()
    result['children'] = list(existing_children.values())
    if 'url' in new:
        result['url'] = new['url']

    return result


def create_local_path(item: Dict, parent_path: Path, skip_existing: bool = True, debug: bool = False) -> bool:
    """
    创建本地文件或文件夹

    Args:
        item: 文件或文件夹信息
        parent_path: 父路径
        skip_existing: 是否跳过已存在的文件
        debug: 调试模式

    Returns:
        bool: 是否成功创建（或已存在）
    """
    item_path = parent_path / item['name']

    if item.get('type') == 'folder':
        # 创建文件夹
        try:
            item_path.mkdir(parents=True, exist_ok=True)
            if debug:
                print(f"    📁 创建文件夹: {item_path.relative_to(Path.cwd())}")
            return True
        except Exception as e:
            if debug:
                print(f"    ✗ 创建文件夹失败: {e}")
            return False

    elif item.get('type') == 'file':
        # 创建空文件
        if skip_existing and item_path.exists():
            if debug:
                print(f"    ⏭️  文件已存在，跳过: {item_path.name}")
            return True

        try:
            # 确保父目录存在
            parent_path.mkdir(parents=True, exist_ok=True)
            item_path.touch()
            if debug:
                size_str = f" [{item.get('size', '')}]" if item.get('size') else ""
                print(f"    📄 创建文件: {item_path.name}{size_str}")
            return True
        except Exception as e:
            if debug:
                print(f"    ✗ 创建文件失败: {e}")
            return False

    return False


async def get_page_items(page, debug: bool = False) -> List[Dict]:
    """
    获取当前页面的所有文件和文件夹

    Returns:
        List[Dict]: 每个元素包含 name, type, size 等信息
    """
    items = await page.evaluate('''() => {
        const results = [];
        const seen = new Set();

        // 查找所有可能包含文件/文件夹的行
        const rows = document.querySelectorAll('tr, .file-item, .item');

        rows.forEach(row => {
            try {
                const rowText = row.innerText || row.textContent || '';

                // 跳过表头
                if (rowText.includes('文件') && rowText.includes('修改时间') &&
                    rowText.includes('大小') && rowText.includes('操作')) {
                    return;
                }

                // 跳过太短的内容
                if (rowText.length < 10) {
                    return;
                }

                // 检查是否包含文件扩展名（判断是否为文件）
                const fileMatch = rowText.match(/([^\\s]+\\.(?:docx|mp4|mp3|pdf|doc|jpg|jpeg|png|gif|zip|rar|7z|xlsx|xls|pptx|ppt|txt|mkv|avi|mov|webm|flac|m4a|aac))/i);

                // 检查是否有文件夹图标 - 扩展选择器
                const hasFolderIcon = row.querySelector('i.fa-folder, i[class*="folder"], .fa-folder-open') !== null;

                // 提取名称 - 更宽松的匹配
                let name = '';
                let type = 'unknown';
                let size = '';

                // 先按行分割，提取有效的名称行
                const lines = rowText.split('\\n').map(l => l.trim()).filter(l => l);

                // 找到第一行作为名称（通常是文件夹名或文件名）
                if (lines.length > 0) {
                    const firstLine = lines[0];

                    // 第一行可能包含制表符分隔的多列，只取第一列作为名称
                    const cleanName = firstLine.split('\\t')[0].trim();

                    // 检查是否为文件夹（没有扩展名，且不是太短）
                    // 文件夹通常有日期前缀或特殊命名模式
                    if (!fileMatch && cleanName.length > 3 && cleanName.length < 200) {
                        // 检查是否是文件夹（常见模式）
                        const isFolderPattern = /^\\d{2}\\./.test(cleanName) ||  // 如 "00.xxx"
                                              /^\\d{4}年/.test(cleanName) ||     // 如 "2026年xxx"
                                              /^[\\u4e00-\\u9fa5]+[（[].*/.test(cleanName) ||  // 如 "主日讲道（xxx）"
                                              /培养同工|主日信息|主日讲道|牧师角|牧会相关|赞美诗/.test(cleanName);  // 特定关键词

                        if (isFolderPattern || hasFolderIcon) {
                            name = cleanName;
                            type = 'folder';
                        }
                    }

                    // 如果是文件
                    if (fileMatch && type === 'unknown') {
                        name = fileMatch[1].trim();
                        type = 'file';

                        // 提取文件大小
                        const sizeMatch = rowText.match(/(\\d+(?:\\.\\d+)?\\s*(?:KB|MB|GB|TB))/i);
                        if (sizeMatch) {
                            size = sizeMatch[1];
                        }
                    }
                }

                // 验证名称有效性
                if (name && name.length > 1 && name.length < 200 &&
                    !name.includes('登录') && !name.includes('注册') &&
                    !name.includes('首页') && !name.includes('上传') &&
                    !seen.has(name)) {
                    seen.add(name);
                    results.push({
                        name: name,
                        type: type,
                        size: size
                    });
                }
            } catch (e) {
                // 忽略错误
            }
        });

        return results;
    }''')

    if debug and items:
        print(f"  [调试] 找到 {len(items)} 个项目:")
        folders = [i for i in items if i['type'] == 'folder']
        files = [i for i in items if i['type'] == 'file']
        print(f"    - 文件夹: {len(folders)} 个")
        print(f"    - 文件: {len(files)} 个")
        for item in items[:5]:  # 只显示前5个
            print(f"      - {item['name']} ({item['type']})" + (f" [{item['size']}]" if item['size'] else ""))
        if len(items) > 5:
            print(f"      - ... 还有 {len(items) - 5} 个")

    return items


async def crawl_directory(page, url: str, depth: int = 0, max_depth: int = 2,
                         debug: bool = False,
                         folder_whitelist: List[str] = None,
                         max_root_folders: int = None,
                         resume_from: str = None,
                         save_progress: bool = True,
                         progress_file: str = ".crawler_progress.json",
                         output_file: str = "directory_structure.json",
                         create_local: bool = True,
                         local_root_path: Path = None,
                         skip_existing: bool = True,
                         parent_local_path: Path = None) -> Dict:
    """
    递归爬取目录结构，边扫描边创建本地目录

    Args:
        page: Playwright 页面对象
        url: 当前页面 URL
        depth: 当前深度
        max_depth: 最大深度
        debug: 调试模式
        folder_whitelist: 文件夹白名单（只扫描指定文件夹）
        max_root_folders: 最多扫描的根文件夹数量
        resume_from: 从指定文件夹名开始恢复
        save_progress: 是否保存进度
        progress_file: 进度文件路径
        output_file: 输出文件路径
        create_local: 是否创建本地目录结构
        local_root_path: 本地根目录路径
        skip_existing: 是否跳过已存在的文件
        parent_local_path: 父级本地路径（内部递归使用）

    Returns:
        Dict: 目录结构树
    """
    indent = "  " * depth
    if folder_whitelist is None:
        folder_whitelist = []

    # 确定当前本地路径
    current_local_path = parent_local_path
    if create_local and local_root_path:
        if depth == 0:
            current_local_path = local_root_path
            # 确保根目录存在
            current_local_path.mkdir(parents=True, exist_ok=True)

    if depth > max_depth:
        return None

    # 访问页面
    if debug:
        print(f"{indent}[深度 {depth}] 访问: {url}")

    await page.goto(url, wait_until="domcontentloaded", timeout=60000)

    # 等待页面加载
    try:
        await page.wait_for_selector('table, .file-list, i.fa-folder', timeout=10000)
    except:
        pass
    await page.wait_for_timeout(3000)

    # 调试：打印页面内容
    if debug:
        page_info = await page.evaluate('''() => {
            // 获取页面标题和内容
            return {
                title: document.title,
                bodyText: document.body.innerText.substring(0, 1000),
                allElements: document.querySelectorAll('*').length,
                buttons: document.querySelectorAll('button, .btn, i[class*="fa"]').length
            };
        }''')
        print(f"  [调试] 页面标题: {page_info['title']}")
        print(f"  [调试] 元素数量: {page_info['allElements']}, 按钮/图标: {page_info['buttons']}")
        print(f"  [调试] 页面内容预览: {page_info['bodyText'][:300]}...")

    # 获取当前页面的所有项目
    items = await get_page_items(page, debug)

    if not items:
        if debug:
            print(f"{indent}  未找到任何项目")
        return None

    # 构建目录树
    result = {
        "name": f"深度{depth}" if depth > 0 else "根目录",
        "type": "folder",
        "url": url,
        "children": []
    }

    # ===== 渐进式爬取变量 =====
    root_folder_count = 0  # 已扫描的根文件夹数量
    resume_mode = resume_from is not None  # 是否处于恢复模式

    # 处理每个项目
    for item in items:
        if item['type'] == 'folder':
            folder_name = item['name']

            # ===== 白名单过滤 =====
            if folder_whitelist and folder_name not in folder_whitelist:
                if debug:
                    print(f"{indent}  ⏭️  跳过（不在白名单）: {folder_name}")
                # 添加未扫描的占位符
                result['children'].append({
                    "name": folder_name,
                    "type": "folder",
                    "children": [],
                    "skipped": True,
                    "reason": "not_in_whitelist"
                })
                continue

            # ===== 恢复模式：跳过直到找到目标文件夹 =====
            if resume_mode:
                if folder_name == resume_from:
                    resume_mode = False  # 找到目标，开始扫描
                    if debug:
                        print(f"{indent}  ▶️  从此处恢复扫描: {folder_name}")
                else:
                    if debug:
                        print(f"{indent}  ⏭️  跳过（恢复模式）: {folder_name}")
                    result['children'].append({
                        "name": folder_name,
                        "type": "folder",
                        "children": [],
                        "skipped": True,
                        "reason": "resume_skip"
                    })
                    continue

            # ===== 最多扫描数量限制（仅对根文件夹有效）=====
            if depth == 0 and max_root_folders is not None:
                if root_folder_count >= max_root_folders:
                    if debug:
                        print(f"{indent}  ⏹️  已达到最大数量限制 ({max_root_folders})")
                    break
                root_folder_count += 1

            if debug:
                print(f"{indent}  📁 [{root_folder_count if depth == 0 else ''}] {folder_name}")

            # ===== 创建本地文件夹 =====
            folder_local_path = None
            if create_local and current_local_path:
                folder_local_path = current_local_path / folder_name
                try:
                    folder_local_path.mkdir(parents=True, exist_ok=True)
                    if debug:
                        print(f"    📁 创建文件夹: {folder_local_path.relative_to(Path.cwd())}")
                except Exception as e:
                    if debug:
                        print(f"    ✗ 创建文件夹失败: {e}")

            # 点击进入文件夹
            try:
                await page.click(f'text="{folder_name}"', timeout=5000)
                await page.wait_for_timeout(1000)

                # 获取新 URL
                current_url = page.url

                # 递归爬取子目录
                child_result = await crawl_directory(
                    page, current_url, depth + 1, max_depth, debug,
                    folder_whitelist=None,  # 子目录不受白名单限制
                    max_root_folders=None,
                    resume_from=None,
                    save_progress=False,  # 子目录不单独保存
                    progress_file=progress_file,
                    output_file=output_file,
                    create_local=create_local,
                    local_root_path=local_root_path,
                    skip_existing=skip_existing,
                    parent_local_path=folder_local_path
                )

                if child_result:
                    child_result['name'] = folder_name
                    result['children'].append(child_result)
                else:
                    # 达到最大深度或子目录为空
                    result['children'].append({
                        "name": folder_name,
                        "type": "folder",
                        "children": []
                    })

                # ===== 保存进度（每扫描完一个根文件夹）=====
                if save_progress and depth == 0:
                    progress_data = {
                        "last_scanned": folder_name,
                        "scanned_count": root_folder_count,
                        "result": result
                    }
                    progress_path = Path(progress_file)
                    with open(progress_path, 'w', encoding='utf-8') as f:
                        json.dump(progress_data, f, ensure_ascii=False, indent=2)
                    # 同时保存到输出文件
                    output_path = Path(output_file)
                    with open(output_path, 'w', encoding='utf-8') as f:
                        json.dump(result, f, ensure_ascii=False, indent=2)
                    if debug:
                        print(f"{indent}    💾 进度已保存")

                # 返回上一级
                await page.go_back()
                await page.wait_for_timeout(500)

            except Exception as e:
                if debug:
                    print(f"{indent}    ✗ 进入文件夹失败: {e}")
                result['children'].append({
                    "name": folder_name,
                    "type": "folder",
                    "error": str(e)
                })

        elif item['type'] == 'file':
            if debug:
                size_str = f" [{item['size']}]" if item['size'] else ""
                print(f"{indent}  📄 {item['name']}{size_str}")

            # ===== 创建本地文件 =====
            if create_local and current_local_path:
                file_path = current_local_path / item['name']
                if skip_existing and file_path.exists():
                    if debug:
                        print(f"    ⏭️  文件已存在，跳过")
                else:
                    try:
                        current_local_path.mkdir(parents=True, exist_ok=True)
                        file_path.touch()
                        if debug:
                            print(f"    📄 创建文件: {item['name']}{size_str}")
                    except Exception as e:
                        if debug:
                            print(f"    ✗ 创建文件失败: {e}")

            result['children'].append({
                "name": item['name'],
                "type": "file",
                "size": item['size']
            })

    return result


async def main():
    """主函数"""
    config = load_config()

    print("=" * 60)
    print("目录结构爬取器 - 边扫描边创建本地目录")
    print("=" * 60)
    print(f"目标网站: {config['base_url']}")
    print(f"爬取深度: {config['max_depth']} 级")
    print(f"输出文件: {config['output_file']}")
    print(f"调试模式: {'开启' if config['debug'] else '关闭'}")
    # ===== 显示渐进式配置 =====
    folder_whitelist = config.get('folder_whitelist', [])
    max_root_folders = config.get('max_root_folders')
    resume_from = config.get('resume_from')
    save_progress = config.get('save_progress', True)
    create_local = config.get('create_local_structure', True)
    local_root_name = config.get('local_root_dir', '根目录')
    skip_existing = config.get('skip_existing_files', True)

    # ===== 显示本地目录创建配置 =====
    if create_local:
        print(f"📁 本地目录: {local_root_name}")
        print(f"📝 跳过已有文件: {'是' if skip_existing else '否'}")

    if folder_whitelist:
        print(f"📋 白名单模式: 只扫描 {len(folder_whitelist)} 个文件夹")
        for fw in folder_whitelist:
            print(f"     - {fw}")
    if max_root_folders:
        print(f"🔢 数量限制: 最多扫描 {max_root_folders} 个根文件夹")
    if resume_from:
        print(f"▶️  恢复模式: 从 '{resume_from}' 开始")
    if save_progress:
        print(f"💾 自动保存: 开启 (每扫描一个文件夹保存一次)")
    print("=" * 60)

    # ===== 加载已存在的目录结构 =====
    existing_structure = None
    output_file = config['output_file']
    if Path(output_file).exists():
        existing_structure = load_existing_structure(output_file)
        if existing_structure:
            print(f"📂 已加载现有目录结构，将合并新内容")

    # ===== 准备本地根目录 =====
    local_root_path = None
    if create_local:
        local_root_path = Path(local_root_name)
        local_root_path.mkdir(parents=True, exist_ok=True)
        print(f"📁 本地根目录: {local_root_path.absolute()}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=config.get('headless', False))
        context = await browser.new_context(
            viewport={'width': 1280, 'height': 720},
            permissions=['clipboard-read', 'clipboard-write']
        )
        page = await context.new_page()

        # 开始爬取
        print("\n开始爬取...")
        print("=" * 60)

        result = await crawl_directory(
            page,
            config['base_url'],
            depth=0,
            max_depth=config['max_depth'],
            debug=config.get('debug', True),
            folder_whitelist=folder_whitelist,
            max_root_folders=max_root_folders,
            resume_from=resume_from,
            save_progress=save_progress,
            progress_file=config.get('progress_file', '.crawler_progress.json'),
            output_file=config['output_file'],
            create_local=create_local,
            local_root_path=local_root_path,
            skip_existing=skip_existing
        )

        await browser.close()

        if result:
            # ===== 合并现有结构 =====
            final_result = result
            if existing_structure:
                print("\n合并目录结构...")
                final_result = merge_structure(existing_structure, result)

            # 保存结果（如果未自动保存）
            if not save_progress:
                output_path = Path(config['output_file'])
                with open(output_path, 'w', encoding='utf-8') as f:
                    json.dump(final_result, f, ensure_ascii=False, indent=2)

            print("\n" + "=" * 60)
            print("爬取完成！")
            print(f"结果已保存到: {Path(config['output_file']).absolute()}")
            if create_local:
                print(f"本地目录: {local_root_path.absolute()}")
            print("=" * 60)

            # 打印统计信息
            def count_items(node):
                if not node or 'children' not in node:
                    return 0, 0
                folders = 0
                files = 0
                for child in node['children']:
                    if child.get('type') == 'folder':
                        folders += 1
                        sub_folders, sub_files = count_items(child)
                        folders += sub_folders
                        files += sub_files
                    elif child.get('type') == 'file':
                        files += 1
                return folders, files

            total_folders, total_files = count_items(final_result)
            print(f"\n统计: 文件夹 {total_folders} 个, 文件 {total_files} 个")

            # 显示跳过的文件夹
            skipped = [c for c in final_result.get('children', []) if c.get('skipped')]
            if skipped:
                print(f"跳过: {len(skipped)} 个文件夹 (未扫描)")


if __name__ == "__main__":
    asyncio.run(main())
