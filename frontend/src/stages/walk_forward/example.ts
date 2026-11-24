const parameters = {min_valid_days: 10, min_shared_instruments: 5};
export default {
  parameters,
  input: {
    evaluation_id: 'example-evaluation', experiment_id: 'example-experiment',
    assessment_window: {start: '2018-10-08', end: '2019-04-26'},
    experiment: {preparation: {settings: {model: 'LightGBM', market: 'test250',
      train_start: '2017-09-25', valid_end: '2018-09-28', label_horizon_days: 1}}},
    trigger: [{metric: 'rank_ic', control: .03, experiment: .16, gain: .13}],
    rule: {...parameters, min_train_gain: .02, max_validation_gain: .005},
    calendar_gap: '',
    windows: [
      {number: 1, train_start: '2017-09-25', train_end: '2018-06-29', score_start: '2018-07-02', score_end: '2018-07-30', score_capacity: 19},
      {number: 2, train_start: '2017-09-25', train_end: '2018-07-30', score_start: '2018-07-31', score_end: '2018-08-28', score_capacity: 19},
      {number: 3, train_start: '2017-09-25', train_end: '2018-08-28', score_start: '2018-08-29', score_end: '2018-09-28', score_capacity: 20},
    ],
  },
};
