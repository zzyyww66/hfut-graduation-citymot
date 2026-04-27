# SPL-ByteTrack 算法说明

本文是毕业设计材料中的简明算法说明。完整实现文档和答辩讲解稿保留在：

- `project_notes/SPL-ByteTrack_最终版算法设计与实现_2026-03-20.md`
- `project_notes/SPL-ByteTrack_答辩讲解版_2026-03-20.md`

## 命名说明

`SPL-ByteTrack` 是本文档对当前改进版 ByteTrack 的命名：

- `S`：Spatial，空间先验
- `P`：Prior，场景先验
- `L`：Lifecycle-aware，生命周期感知

代码中并没有单独新增 `SPLByteTrack` 类。实际类名仍然是 BoxMOT 中的 `ByteTrack`，核心实现在：

- `boxmot/trackers/bytetrack/bytetrack.py`
- `boxmot/trackers/bytetrack/spatial_prior.py`
- `boxmot/trackers/bytetrack/basetrack.py`

## 问题背景

原始 ByteTrack 的核心优势是高分检测和低分检测的两阶段 IoU 关联，它简单、快速、稳定。但在固定监控场景中，常见问题包括：

- 遮挡后目标重新出现时容易产生新 ID。
- 画面中心区域的未匹配检测可能被误认为新目标。
- 目标从边缘离场和中心遮挡丢失没有被区分。
- 固定机位下长期稳定的入口区域、活动区域没有被利用。

因此，本项目没有推翻 ByteTrack 主干，而是重点改进其生命周期决策。

## 核心思想

SPL-ByteTrack 的一句话概括：

> 保留 ByteTrack 高低分两阶段关联主干，把“新 ID 该不该生、旧 ID 该不该恢复、轨迹该离场还是长期保留”显式建模。

主要改进包括：

1. 新生门控：未匹配高分检测不会无条件生成新轨迹。
2. recent-lost 恢复：短时断链优先尝试恢复旧 ID。
3. 长期身份恢复：保留长期丢失轨迹的身份记忆，用于后续恢复。
4. exit zone：边缘丢失更倾向判断为离场。
5. spatial prior：从固定机位数据中学习入口区域和核心活动区域。
6. pending birth：对可疑新生进行确认，抑制噪声和重复 ID。
7. 代价矩阵向量化：对 lost / long-term recovery 的匹配成本进行工程优化。

## 与原始 ByteTrack 的关系

| 流程 | 原始 ByteTrack | SPL-ByteTrack |
| --- | --- | --- |
| 高分检测关联 | 保留 | 保留 |
| 低分检测补关联 | 保留 | 保留 |
| 未匹配高分检测 | 容易直接新生 | 先经过新生门控和恢复判断 |
| lost 轨迹 | 超时删除 | 短时恢复或进入长期记忆 |
| 场景空间信息 | 基本不使用 | 学习入口和核心活动区域 |
| 边缘离场 | 主要按时间删除 | 结合 exit zone 判断 |
| ReID 使用 | 依具体 tracker 配置 | 主要用于高风险恢复阶段 |

## 关键文件

| 文件 | 说明 |
| --- | --- |
| `boxmot/trackers/bytetrack/bytetrack.py` | 改进版 ByteTrack 主流程 |
| `boxmot/trackers/bytetrack/spatial_prior.py` | 空间先验统计和区域判断 |
| `boxmot/trackers/bytetrack/basetrack.py` | 轨迹状态和生命周期信息 |
| `boxmot/configs/trackers/bytetrack.yaml` | 当前仓库内的 ByteTrack 基础参数 |
| `boxmot/configs/trackers/bytetrack_dual_tuned.yaml` | 双数据集调优参数 |
| `tests/unit/test_trackers.py` | 生命周期和 ReID 恢复相关单元测试 |

## 可讲给老师的三句话

1. 本算法没有推翻 ByteTrack，而是保留其稳定的高低分两阶段关联主干。
2. 改进重点不是简单增加 ReID，而是让轨迹生命周期管理更符合固定监控场景。
3. 算法利用“边缘更像离场、中心更像旧 ID 回归、固定机位入口区域长期稳定”这几个先验，减少误新生和 ID 断裂。

## 实验材料

实验记录和答辩材料位于 `project_notes/`。建议优先阅读：

- `project_notes/SPL-ByteTrack_答辩讲解版_2026-03-20.md`
- `project_notes/SPL-ByteTrack_最终版算法设计与实现_2026-03-20.md`
- `project_notes/SOMPT22_ByteTrack_DualTuned_消融实验_2026-03-21.md`
- `project_notes/ByteTrack_双数据集联合最优参数与SOMPT22_MOT20对比_2026-03-20.md`
