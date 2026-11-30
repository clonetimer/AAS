# 智能诊断设计 P1-A：正常行为候选与开发验证
## 入口
在 AAS 的智能诊断设计页面，完成 P0 冻结项目，点击“自动设计异常检测算法”。系统显示任务进度，完成后自动展示各候选和 DOR 综合判定、覆盖率、已判定且已知标签的误报/漏报、未决、耗时、可用工况和经验 p 值曲线。已完成的冻结项目只允许查看，不重复调参。可取消正在运行的工作进程。项目报告保存于原有独立 CSV SQLite 数据库，不写历史遥测库，不发布到原模型注册表。
## 真实计算与范围
- autogen 固定提交 f1c96419e7d08ac46ffd050407163befc9480f4d 的新增正常-only provider：统计偏差、PCA 残差（多维且源秩允许）、Isolation Forest；相同参量，按工况 TRAIN 拟合（至少20行、最多8个工况）。原 R95 无标签故障排名拒绝保留。
- DOR 固定提交 604fea653fb9f3f640ac2693496fff24d5dcd097 的真实 FEC anomaly_score_bridge、fec_core 与 DOR arbiter 源文件，精确 Git blob 验证，不复制/重写算法。CAL 每工况至少20个可评分的可信正常行，alpha=.1；工况缺失/未覆盖拒答。候选综合由既有 DOR 保守仲裁执行。正常-only TRAIN 不自动宣称故障效果最优。开发验证对照不选胜者，不改阈值。
- AAS 可信父进程校验整个冻结源文件，按行范围输出 TRAIN/CAL/VAL 分角色、无标签的观测；工作进程先 TRAIN 拟合再读取 CAL/VAL；无 FINAL payload，开发验证标签仅父进程事后评估。接口/文件隔离不是 OS 沙箱；未评分最终留出，不宣称独立性。每行分数不是故障概率，未知标签不能用来评价漏报或误报。工况按原值哈希传递；原文只用于报告。暂不编译机理、时序模型、模型序列化或部署。 
## 本地运行组件
构建侧先取得精确版本的两个仓库源码（git clone/checkout pinned refs），运行：
python -m scripts.prepare_diagnostic_design_runtime --autogen <autogen checkout> --dor <DOR checkout> --out <AAS>/runtime/diagnostic_design
组件仅含六个已核验的上游源文件与来源记录。运行侧使用独立 CPython 3.11，安装 requirements-diagnostic-design-runtime.txt 中的依赖。若 AAS 使用 Python3.8，管理员将 AAS_DESIGN_PYTHON 设置为该独立环境的 python.exe；AAS_DESIGN_PROVIDER_ROOT 可指定已校验组件目录。没有组件或不兼容时显示明确错误，不替换为模拟模型。无自动网络调用或第三方遥测上传。真实 CI 会用两个仓库精确 commit 构建组件；完整旧版 Windows 离线包集成尚未完成。
