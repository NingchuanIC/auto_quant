# Qlib 表格模型

本目录记录项目拟使用的 Qlib 原生表格模型。模型实现由项目 Conda 环境中的 `pyqlib` 提供，训练权重在实验时生成；这些模型不要求把日频数据改成时间序列张量。每轮只选择一个模型；实验组和对照组共用模型及参数，唯一的输入特征差异是新因子。

## LightGBM

Qlib 类：`qlib.contrib.model.gbdt.LGBModel`。适合以表格因子快速建立非线性预测基准；叶节点优先生长，需要关注过拟合。项目当前默认参数：`loss=mse`、`max_depth=8`、`num_leaves=210`、`learning_rate=0.2`、`num_boost_round=1000`、`early_stopping_rounds=50`、`num_threads=4`、`seed=42`。其中最大深度、叶节点、学习率、训练轮数和提前停止轮数可在实验准备页面修改。

## XGBoost

Qlib 类：`qlib.contrib.model.xgboost.XGBModel`。同样用于表格特征的非线性预测，可用于检验因子改善是否依赖某一种模型。当前项目传入 `objective=reg:squarederror`、`max_depth=8`、`learning_rate=0.2`、`num_boost_round=1000`、`early_stopping_rounds=50`、`nthread=4`、`seed=42`；前四个可在实验准备页面修改，叶节点数不适用。

## LinearModel

Qlib 类：`qlib.contrib.model.linear.LinearModel`。适合建立简单、可解释的线性基准，不能直接表达非线性关系。Qlib 构造参数：`estimator`（`ols`、`nnls`、`ridge`、`lasso`；默认 `ols`）、`alpha`（正则强度，默认 `0.0`，仅 ridge/lasso 支持非零值）、`fit_intercept`（是否拟合截距，默认 `false`）、`include_valid`（是否把验证集合并训练，默认 `false`；为保留独立验证集应维持默认）。无树深、叶节点、学习率或迭代提前停止参数。

## MLP

Qlib 类：`qlib.contrib.model.pytorch_nn.DNNModelPytorch`，默认网络为 `qlib.contrib.model.pytorch_nn.Net`。适合在表格特征上研究非线性关系；需要 PyTorch，训练开销与调参需求可能较高。Qlib 构造参数包括 `lr=0.001`、`max_steps=300`、`batch_size=2000`、`early_stop_rounds=50`、`eval_steps=20`、`optimizer=gd`、`loss=mse`、`GPU=0`、`seed=None`、`weight_decay=0.0`；网络参数包括 `input_dim`、`output_dim=1`、`layers=(256,)`、`act=LeakyReLU`。Qlib 的网络默认 `input_dim=360`，接入本项目时必须按实际输入列数设置，实验组与对照组的列数不同。项目采用 CPU、seed=42，并按两组实际输入列数分别设置 input_dim。实验设置中可调整学习率、最大训练步数、批次大小、隐藏层节点、提前停止次数、验证间隔、优化器和权重衰减；优化器只支持 gd 与 adam。

模型选择应以时间外验证、数据覆盖、运行成本和实验组相对对照组的改善为依据；不应根据名称预设某个模型一定更准确。

### 数据与参数说明

用户未明确的设置沿用现有 LightGBM 默认值；线性模型和 MLP 的专属参数采用上述 Qlib 默认值。选择线性模型时，正则强度只适用于 ridge 和 lasso；验证集不参与拟合。MLP 的提前停止次数按验证次数计数，每隔 eval_steps 步验证一次。Qlib 的 MLP 默认 IC 验证依赖每个验证日有足够的有效横截面样本；小股票池和标签缺失可能导致训练失败。
