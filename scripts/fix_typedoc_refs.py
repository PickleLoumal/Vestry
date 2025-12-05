#!/usr/bin/env python3
"""
后处理 TypeDoc 生成的 Markdown 文件：
1. 转义 autorefs 无法解析的 TypeScript 类型
2. 修复无效的内部锚点链接
"""

import re
from pathlib import Path


def fix_markdown_file(file_path: Path) -> bool:
    """修复单个 Markdown 文件中的类型引用和锚点链接。"""
    content = file_path.read_text(encoding="utf-8")
    original = content
    
    # ========== 修复 TypeScript 类型引用 ==========
    
    # 转义元组类型: [`string`, `string`] -> \[`string`, `string`\]
    content = re.sub(
        r'\[`([^`]+)`, `([^`]+)`\]',
        r'\\[`\1`, `\2`\\]',
        content
    )
    
    # 转义空引用: [] -> \[\]
    content = re.sub(r'(?<!\[)\[\](?!\])', r'\\[\\]', content)
    
    # 转义复杂泛型类型中的方括号
    # readonly `unknown`[] -> readonly `unknown`\[\]
    content = re.sub(
        r'(`[^`]+`)\[\]',
        r'\1\\[\\]',
        content
    )
    
    # ========== 修复无效锚点链接 ==========
    
    # 修复双井号: ##private -> #private
    content = re.sub(r'\.md##', '.md#', content)
    
    # 移除包含斜杠的锚点链接 (如 #/agents/chat/analyze)
    # [text](file.md#/path/to/anchor) -> [text](file.md)
    content = re.sub(
        r'\]\(([^)]+\.md)#/[^)]+\)',
        r'](\1)',
        content
    )
    
    # 移除包含 $ 的锚点链接 (如 #$defs)
    # [text](file.md#$defs) -> [text](file.md)
    content = re.sub(
        r'\]\(([^)]+\.md)#\$[^)]*\)',
        r'](\1)',
        content
    )
    
    if content != original:
        file_path.write_text(content, encoding="utf-8")
        return True
    return False


def main():
    """修复 second_brain/frontend/api 目录下的所有 Markdown 文件。"""
    api_dir = Path("second_brain/frontend/api")
    
    if not api_dir.exists():
        print(f"目录不存在: {api_dir}")
        return
    
    fixed_count = 0
    for md_file in api_dir.rglob("*.md"):
        if fix_markdown_file(md_file):
            fixed_count += 1
            print(f"已修复: {md_file}")
    
    print(f"\n共修复 {fixed_count} 个文件")


if __name__ == "__main__":
    main()

