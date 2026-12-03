"""Qlib tabular model adapters shared by preparation and training."""
from functools import partial


def create_tabular_model(settings, input_dim, *, seed=42):
    if settings.model == 'LinearModel':
        from qlib.contrib.model.linear import LinearModel
        return LinearModel(estimator=settings.linear_estimator, alpha=settings.linear_alpha,
                           fit_intercept=settings.linear_fit_intercept, include_valid=False)
    if settings.model == 'MLP':
        from torch.optim.lr_scheduler import ReduceLROnPlateau
        from qlib.contrib.model.pytorch_nn import DNNModelPytorch
        scheduler = partial(ReduceLROnPlateau, mode='min', factor=0.5, patience=10,
                            threshold=0.0001, threshold_mode='rel', cooldown=0, min_lr=0.00001, eps=1e-8)
        return DNNModelPytorch(GPU=-1, seed=seed, lr=settings.mlp_learning_rate,
                               max_steps=settings.mlp_max_steps, batch_size=settings.mlp_batch_size,
                               early_stop_rounds=settings.mlp_early_stop_rounds,
                               eval_steps=settings.mlp_eval_steps, optimizer=settings.mlp_optimizer,
                               weight_decay=settings.mlp_weight_decay, scheduler=scheduler,
                               pt_model_kwargs={'input_dim': input_dim, 'layers': (settings.mlp_hidden_size,)})
    raise ValueError(f'不支持的表格模型：{settings.model}')
