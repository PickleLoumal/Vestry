"""
功能：解析项目依赖，生成 NetworkX 图，并利用 PyVis 导出交互式 HTML。
使用 AST 真实分析代码中的 import 关系。
"""

import ast
import networkx as nx
from pyvis.network import Network
from pathlib import Path
import os


def extract_imports(file_path: Path) -> list[str]:
    """从 Python 文件中提取所有 import 语句。"""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=str(file_path))
    except (SyntaxError, UnicodeDecodeError):
        return []
    
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.append(node.module)
    return imports


def get_module_name(file_path: Path, root: Path) -> str:
    """将文件路径转换为模块名。"""
    relative = file_path.relative_to(root.parent)
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def build_backend_graph():
    print("正在构建后端架构图谱...")
    
    vestry_root = Path("vestry")
    if not vestry_root.exists():
        print(f"错误: 找不到 vestry 目录")
        return
    
    G = nx.DiGraph()
    
    # 定义层级颜色
    layer_colors = {
        "domain": "#4CAF50",       # 绿色 - 核心
        "application": "#2196F3",   # 蓝色 - 应用
        "infrastructure": "#FF9800", # 橙色 - 基础设施
        "presentation": "#9C27B0",  # 紫色 - 展示
        "agents": "#F44336",        # 红色 - 代理
        "orchestrator": "#795548",  # 棕色 - 编排
    }
    
    # 收集所有模块
    modules = {}
    for py_file in vestry_root.rglob("*.py"):
        if "__pycache__" in str(py_file):
            continue
        module_name = get_module_name(py_file, vestry_root)
        if module_name:
            modules[module_name] = py_file
    
    # 为每个模块添加节点
    for module_name, file_path in modules.items():
        parts = module_name.split(".")
        # 确定层级
        layer = parts[1] if len(parts) > 1 else "vestry"
        color = layer_colors.get(layer, "#607D8B")
        
        # 简化显示名称
        if len(parts) > 2:
            display_name = ".".join(parts[1:])  # 去掉 vestry 前缀
        else:
            display_name = module_name
        
        G.add_node(
            module_name, 
            label=display_name,
            title=f"{module_name}\n{file_path}",
            color=color,
            group=layer
        )
    
    # 分析导入关系，添加边
    for module_name, file_path in modules.items():
        imports = extract_imports(file_path)
        for imp in imports:
            # 只关注 vestry 内部的导入
            if imp.startswith("vestry.") and imp in modules:
                G.add_edge(module_name, imp)
            # 处理相对导入（from vestry.xxx import）
            elif imp.startswith("vestry"):
                # 尝试找到匹配的模块
                for target in modules:
                    if target.startswith(imp):
                        G.add_edge(module_name, target)
                        break
    
    # 移除孤立节点（没有任何连接的模块）
    isolated = list(nx.isolates(G))
    G.remove_nodes_from(isolated)
    print(f"移除了 {len(isolated)} 个孤立模块")
    
    # 计算节点大小（基于入度 - 被依赖次数）
    in_degrees = dict(G.in_degree())
    for node in G.nodes:
        G.nodes[node]['size'] = max(10, in_degrees.get(node, 0) * 5 + 10)
    
    print(f"图谱包含 {G.number_of_nodes()} 个模块, {G.number_of_edges()} 条依赖关系")
    
    # PyVis 可视化配置
    net = Network(
        height="900px", 
        width="100%", 
        bgcolor="#1a1a2e", 
        font_color="#eee",
        cdn_resources="remote",
        directed=True
    )
    net.from_nx(G)
    
    # 设置完整选项
    net.set_options("""
    {
        "configure": {
            "enabled": true,
            "filter": ["physics", "layout"],
            "showButton": true
        },
        "physics": {
            "enabled": true,
            "hierarchicalRepulsion": {
                "centralGravity": 0.0,
                "springLength": 150,
                "springConstant": 0.01,
                "nodeDistance": 180
            },
            "solver": "hierarchicalRepulsion",
            "stabilization": {
                "enabled": true,
                "iterations": 200,
                "updateInterval": 25
            }
        },
        "layout": {
            "hierarchical": {
                "enabled": true,
                "direction": "LR",
                "sortMethod": "directed",
                "levelSeparation": 200,
                "nodeSpacing": 100
            }
        },
        "nodes": {
            "shape": "dot",
            "font": {
                "size": 12,
                "face": "monospace",
                "color": "#fff"
            },
            "borderWidth": 2
        },
        "edges": {
            "color": {
                "color": "#555",
                "highlight": "#fff"
            },
            "smooth": {
                "type": "cubicBezier",
                "forceDirection": "horizontal"
            },
            "arrows": {
                "to": {
                    "enabled": true,
                    "scaleFactor": 0.5
                }
            }
        },
        "interaction": {
            "hover": true,
            "tooltipDelay": 100,
            "navigationButtons": true,
            "keyboard": {
                "enabled": true
            },
            "zoomView": true
        }
    }
    """)
    
    # 输出 HTML
    output_dir = "second_brain/static/graphs"
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, "backend_architecture.html")
    
    abs_output_path = os.path.abspath(output_path)
    net.save_graph(abs_output_path)
    print(f"架构图已生成: {abs_output_path}")
    
    # 输出统计信息
    print("\n层级统计:")
    layer_counts = {}
    for node in G.nodes:
        parts = node.split(".")
        layer = parts[1] if len(parts) > 1 else "root"
        layer_counts[layer] = layer_counts.get(layer, 0) + 1
    for layer, count in sorted(layer_counts.items()):
        print(f"  {layer}: {count} 个模块")


if __name__ == "__main__":
    build_backend_graph()
