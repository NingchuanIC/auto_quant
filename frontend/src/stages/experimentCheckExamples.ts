import {diagnosticExample} from './factorDiagnosticExample';

export const pairedExample = diagnosticExample;
export const sensitivityExample = {
  parameters: {...pairedExample.parameters, parameter: 'max_depth', reference_experiment_id: 'example-experiment'},
  input: {
    parameter: 'max_depth',
    reference_experiment_id: 'example-experiment',
    variants: [4, 8, 12].map((value, index) => ({
      value,
      scope: {...pairedExample.input, source_artifact_ids: [index === 1 ? 'example-experiment' : `example-depth-${value}`]},
    })),
  },
};
export const ablationExample = {
  parameters: {...pairedExample.parameters, factor_id: 'factor-volume'},
  input: {
    scope: pairedExample.input,
    factor_id: 'factor-volume',
    factor_name: '五日量比',
    training: {preparation: {settings: {model: 'LightGBM', train_start: '2017-09-25', train_end: '2018-06-29'}}},
  },
};
export const riskExample = {
  parameters: {...pairedExample.parameters, risk: 'lagged_volatility'},
  input: {...pairedExample.input, risk: 'lagged_volatility'},
};
export const robustnessExample = {
  parameters: pairedExample.parameters,
  input: {
    ...pairedExample.input,
    windows: [
      {window: {start: '2018-07-02', end: '2018-07-30'}, signal_window: {start: '2018-07-02', end: '2018-07-26'}},
      {window: {start: '2018-07-31', end: '2018-08-28'}, signal_window: {start: '2018-07-31', end: '2018-08-24'}},
      {window: {start: '2018-08-29', end: '2018-09-28'}, signal_window: {start: '2018-08-29', end: '2018-09-26'}},
    ],
  },
};
