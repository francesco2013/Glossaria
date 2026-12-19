import type { ProviderInfo } from '../types';

type ProviderKeyOrigin = NonNullable<ProviderInfo['key_origin']>;

interface KeyOriginMeta {
  editLabel: string;
  sourceLabel: string;
  fromEnvironment: boolean;
  canClear: boolean;
  dotClass: string;
}

const KEY_ORIGIN_META: Record<ProviderKeyOrigin, KeyOriginMeta> = {
  config: {
    editLabel: 'Replace key',
    sourceLabel: 'Saved in local config (0600)',
    fromEnvironment: false,
    canClear: true,
    dotClass: 'bg-success',
  },
  environment: {
    editLabel: 'Override key',
    sourceLabel: '',
    fromEnvironment: true,
    canClear: false,
    dotClass: 'bg-accent',
  },
  draft: {
    editLabel: 'Replace key',
    sourceLabel: '',
    fromEnvironment: false,
    canClear: false,
    dotClass: 'bg-accent',
  },
};

const UNKNOWN_ORIGIN_META: KeyOriginMeta = {
  editLabel: 'Replace key',
  sourceLabel: '',
  fromEnvironment: false,
  canClear: false,
  dotClass: 'bg-accent',
};

export function keyOriginMeta(origin: ProviderInfo['key_origin']): KeyOriginMeta {
  return origin ? KEY_ORIGIN_META[origin] : UNKNOWN_ORIGIN_META;
}

export function keyOriginSourceLabel(
  provider: Pick<ProviderInfo, 'key_origin' | 'env_vars' | 'key_env_var'>,
): string {
  const meta = keyOriginMeta(provider.key_origin);
  if (meta.fromEnvironment) {
    return `Loaded from ${provider.key_env_var || provider.env_vars[0] || 'the environment'}`;
  }
  return meta.sourceLabel;
}
