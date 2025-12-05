"""
功能：递归遍历 vestry 目录，为每个 Python 模块生成对应的 Markdown 文档文件。
支持 Pydantic 模型解析。
"""

import mkdocs_gen_files
from pathlib import Path

# 配置源代码根目录 (根据实际项目结构调整，这里假设是 vestry)
src_root = Path("vestry")
tests_root = Path("tests")

def generate_docs(root_path: Path, reference_path: str):
    for path in sorted(root_path.rglob("*.py")):
        # 排除缓存
        if "__pycache__" in path.parts:
            continue
            
        # 特殊处理 tests 目录
        if "tests" in path.parts:
            # 只包含 factories
            if "factories" not in path.parts:
                continue

        # 构建模块路径
        # 如果是 tests/factories/domain.py -> tests.factories.domain
        # 如果是 vestry/domain/entities.py -> vestry.domain.entities
        module_path = path.relative_to(root_path.parent).with_suffix("")
        doc_path = path.relative_to(root_path.parent).with_suffix(".md")
        full_doc_path = Path(reference_path, doc_path)

        # 处理 __init__.py
        parts = list(module_path.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
            doc_path = doc_path.with_name("index.md")
            full_doc_path = full_doc_path.with_name("index.md")
        elif parts[-1] == "__main__":
            continue

        # 写入虚拟 Markdown 文件
        with mkdocs_gen_files.open(full_doc_path, "w") as fd:
            identifier = ".".join(parts)
            print(f"::: {identifier}", file=fd)

        # 设置编辑路径
        mkdocs_gen_files.set_edit_path(full_doc_path, path)

# 生成 vestry 文档
generate_docs(src_root, "reference")
# 生成 tests/factories 文档 (如果有)
if tests_root.exists():
    generate_docs(tests_root, "reference")

