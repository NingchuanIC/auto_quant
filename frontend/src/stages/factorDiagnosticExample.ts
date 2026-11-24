const parameters = {split: 'validation', min_valid_days: 10, min_instruments: 20};
export const diagnosticExample = {
  parameters,
  input: {
    ...parameters,
    source_artifact_ids: ['example-experiment'],
    window: {start: '2018-07-02', end: '2018-09-28'},
    signal_window: {start: '2018-07-02', end: '2018-09-26'},
    expected_signal_days: 62,
    market: 'stock',
    pool: 'test250',
    label_horizon_days: 1,
    baseline: [{key: 'BASE_1', name: 'ROC5', expression: 'Ref($close, 5)/$close'}],
    candidates: [{key: 'NEW_1', name: '五日量比', expression: '$volume/Mean($volume, 5)'}],
    recorders: [
      {group: 'control', experiment_id: '1', recorder_id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'},
      {group: 'experiment', experiment_id: '1', recorder_id: 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'},
    ],
    validation_records: true,
    label_fingerprint: null,
    fields: ['$close', '$volume'],
    dataset_fingerprint: '0'.repeat(64),
  },
};
