# 2026-10-06 evidence 与 demo seed 提交归属

本记录仅补齐已合并源码的 Linear 归属，不改变产品行为。

原工作区以 `f9e56fd864b8bd8649881aa85b3fd9094747af6d` 为基线，
六个修复 slice 与一个独立 seed slice 共七个提交、21 个改动文件，
已进入 `main`，源码范围终点为
`f4e9ecbc3e63a05d2989bb7e288c56d3e5279e99`。
转移分支 `codex/vestry-evidence-handoff-20261006` 已删除。

## 提交与 Linear 映射

| Linear | 范围 | 原源码提交 | 估点 |
| --- | --- | --- | --- |
| [VES-1170](https://linear.app/pickle-loumal/issue/VES-1170/按业务期初日期恢复导入账户的历史余额可见性) | 导入账户历史余额 | [8416cb0d](https://github.com/PickleLoumal/Vestry/commit/8416cb0db454a2b9153fdcbedaec17499ac8cb24) | 3 |
| [VES-1171](https://linear.app/pickle-loumal/issue/VES-1171/保留来源数量身份并贯通复合周期单位的计算与核验) | 来源数量与复合周期单位 | [35babf87](https://github.com/PickleLoumal/Vestry/commit/35babf87ed45039b99f14ba17d95209f8d35c092) | 8 |
| [VES-1172](https://linear.app/pickle-loumal/issue/VES-1172/为来源绑定的分析表达式支持极值和变化幅度) | 极值与变化幅度 | [1f3dadee](https://github.com/PickleLoumal/Vestry/commit/1f3dadee41b178f42ac48026b6428d4ce9399e88) | 5 |
| [VES-1173](https://linear.app/pickle-loumal/issue/VES-1173/在引用绑定失败时保留来源身份并提供可定位修订诊断) | 引用失败来源诊断 | [1e7fe583](https://github.com/PickleLoumal/Vestry/commit/1e7fe58315b2f190612238c2401d8111ab2a98f5) | 5 |
| [VES-1174](https://linear.app/pickle-loumal/issue/VES-1174/让技能分类器推荐保持建议并保留显式加载约束) | 技能推荐保持建议 | [ca4e82a6](https://github.com/PickleLoumal/Vestry/commit/ca4e82a69a040e2acf8418c2b0548eedb81e559b) | 3 |
| [VES-1175](https://linear.app/pickle-loumal/issue/VES-1175/纠正金融证据写作契约中的关系公式与推断边界) | 金融证据写作契约 | [236826cc](https://github.com/PickleLoumal/Vestry/commit/236826ccdc8348e06e0c3e200f85d016858e3302) | 3 |
| [VES-1176](https://linear.app/pickle-loumal/issue/VES-1176/扩展按日期与用户隔离的演示账本及周期来源) | 日期隔离的 demo seed | [f4e9ecbc](https://github.com/PickleLoumal/Vestry/commit/f4e9ecbc3e63a05d2989bb7e288c56d3e5279e99) | 8 |

以上 issue 均属于 Vestry / Product，负责人 Jiajun Jiang，
状态为 `Ready to deploy`。每个 issue 已记录完整原提交哈希、
提交链接、验收范围和已知验证限制，并经 canonical read-back 核对。

原七个源码提交在 Linear 通道恢复前完成，提交标题没有 issue 编号。
本记录的提交标题显式包含 VES-1170、VES-1171、VES-1172、VES-1173、
VES-1174、VES-1175、VES-1176，使后续发布范围能够提取全部七个 key；
本记录不替换或重写已共享的原提交。

VES-1151 的 values/ref 协议改造和 VES-1156 的其他金融技能重构
仍为独立未完成工作；相关 issue 保持 In Progress。
本轮未把 VES-1124 等历史交付当作当前修复归属。

## 验证记录及边界

当前会话核对全部 20 个修复文件 SHA256 与原工作区一致，
seed blob 为 `482a9ed2b9c868c0512cf579db494f2c412382fd`；
Python AST 和 `git diff --check` 通过。未在当前会话重跑 pytest。

原会话已记录：

- 核心回归：582 passed / 1 baseline failed / 1 skipped；
  存量失败是
  `tests/attribution/test_tool_evidence.py::test_transaction_query_promotes_matched_count_with_canonical_scope`。
- 原生回归：99 passed / 1 baseline failed；
  `test_pty_has_controlling_terminal` 发生 ioctl 环境错误。
- 历史净资产、复合周期来源证明和专用极值程序各三次真实端到端验证。
  极值后续三次应用后复测受 DeepSeek 402 阻塞。
- seed dry-run：2026-07-21 为 874 条，2026-10-06 为 1165 条；
  未执行数据库写入或重置，完整真实写入回归仍未运行。

金融正文仍有有符号贡献解释等语义错误；
五项联合端到端验收尚未全部通过。
VES-1175 仅交付写作契约修正，不能代表整个金融语义问题已解决。
本轮未执行数据库迁移、Desktop 打包、发布或部署；
`Ready to deploy` 不等于已上线。
