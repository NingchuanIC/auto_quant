import type { ChatInteraction, PreparationSettings } from './api';

const labels:Record<string,string>={instrument_limit:'标的数量上限',max_depth:'树最大深度',num_leaves:'叶节点数',learning_rate:'学习率',num_boost_round:'训练轮数',early_stopping_rounds:'提前停止轮数',linear_estimator:'线性模型估计器',linear_alpha:'正则强度',linear_fit_intercept:'拟合截距',mlp_learning_rate:'MLP 学习率',mlp_max_steps:'MLP 训练步数',mlp_batch_size:'MLP 批次大小',mlp_hidden_size:'MLP 隐藏层',mlp_early_stop_rounds:'MLP 提前停止轮数',mlp_eval_steps:'MLP 验证间隔',mlp_optimizer:'MLP 优化器',mlp_weight_decay:'MLP 权重衰减',train_start:'训练开始',train_end:'训练结束',valid_start:'验证开始',valid_end:'验证结束',test_start:'测试开始',test_end:'测试结束'};
const markets:Record<string,string>={test250:'测试250',csi300:'沪深300',csi500:'中证500',all:'全部 A 股',main_dev:'期货动态主力开发池'};

export function ChatExperimentSettings({interaction,value,onChange,disabled}:{interaction:ChatInteraction;value:PreparationSettings;onChange:(next:PreparationSettings)=>void;disabled:boolean}){
  const properties=interaction.schema?.properties??{};
  const update=(key:string,next:unknown)=>onChange({...value,[key]:next} as PreparationSettings);
  const visible=(key:string)=>{
    if(key.startsWith('mlp_'))return value.model==='MLP';
    if(key.startsWith('linear_'))return value.model==='LinearModel';
    if(['max_depth','num_leaves','learning_rate','num_boost_round','early_stopping_rounds'].includes(key))return value.model==='LightGBM'||value.model==='XGBoost';
    if(key==='instrument_limit')return value.asset_type==='stock';
    return true;
  };
  return <fieldset disabled={disabled} className="chat-settings-form"><div className="chat-settings-grid"><label>研究类型<input value={value.asset_type==='future'?'期货':'股票'} readOnly/></label><label>{value.asset_type==='future'?'期货池':'股票池'}<select value={value.market} onChange={e=>update('market',e.target.value)}>{interaction.market_options?.map(item=><option key={item} value={item}>{markets[item]??item}</option>)}</select></label><label>模型<select value={value.model} onChange={e=>update('model',e.target.value)}>{interaction.model_options?.map(item=><option key={item}>{item}</option>)}</select></label>{Object.entries(properties).filter(([key])=>key in labels&&visible(key)).map(([field,schema])=><label key={field}>{labels[field]}{schema.enum?<select value={String(value[field as keyof PreparationSettings])} onChange={e=>update(field,e.target.value)}>{schema.enum.map(option=><option key={option}>{option}</option>)}</select>:schema.type==='boolean'?<input type="checkbox" checked={Boolean(value[field as keyof PreparationSettings])} onChange={e=>update(field,e.target.checked)}/>:<input type={schema.format==='date'?'date':'number'} value={String(value[field as keyof PreparationSettings]??'')} min={schema.minimum??schema.exclusiveMinimum} max={schema.maximum} step={schema.type==='integer'?1:'any'} onChange={e=>update(field,schema.format==='date'?e.target.value:e.target.value===''?null:Number(e.target.value))}/>}</label>)}</div></fieldset>;
}
