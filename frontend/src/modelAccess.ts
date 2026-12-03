export const providers = {
  deepseek: {label: 'DeepSeek', models: ['deepseek-flash', 'deepseek-v4-pro'], efforts: ['none', 'low', 'high', 'max']},
  openai: {label: 'OpenAI', models: ['gpt-5.4', 'gpt-5.4-mini'], efforts: ['none', 'low', 'medium', 'high', 'xhigh']},
};
export type Provider = keyof typeof providers;
export type ModelConfig = {provider: Provider; api_key: string; model: string; reasoning_effort: string};
export type ModelAccess = ModelConfig | string;

const storageKey = (owner: string) => `quant-model-access:${owner}`;

export function defaultModelConfig(provider: Provider = 'deepseek', api_key = ''): ModelConfig {
  return {provider, api_key, model: providers[provider].models[0], reasoning_effort: 'none'};
}

export function modelAccessBody(access: ModelAccess) {
  if (typeof access !== 'string') return {llm: access};
  return access ? {deepseek_api_key: access} : {llm: null};
}

export function loadModelAccess(owner: string): ModelAccess {
  try {
    const saved = sessionStorage.getItem(storageKey(owner));
    if (saved !== null) {
      const config = JSON.parse(saved) as ModelConfig | null;
      if (config && Object.hasOwn(providers, config.provider) && typeof config.api_key === 'string' && config.api_key.trim()
          && providers[config.provider].models.includes(config.model)
          && providers[config.provider].efforts.includes(config.reasoning_effort)) return config;
    }
    if (sessionStorage.getItem('quant-deepseek-key-owner') === owner)
      return sessionStorage.getItem('quant-deepseek-key')?.trim() ?? '';
  } catch { /* Private browsing can disable storage. */ }
  return '';
}

export function storeModelAccess(owner: string, access: ModelConfig | '') {
  try {
    if (access) sessionStorage.setItem(storageKey(owner), JSON.stringify(access));
    else sessionStorage.removeItem(storageKey(owner));
    if (sessionStorage.getItem('quant-deepseek-key-owner') === owner) {
      sessionStorage.removeItem('quant-deepseek-key');
      sessionStorage.removeItem('quant-deepseek-key-owner');
    }
  } catch { /* Private browsing can disable storage. */ }
}
