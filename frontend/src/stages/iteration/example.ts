export default {input: {
  completed_iteration: 1,
  assessment: '模型回测中，实验组的排序能力略有提升，两组累计收益接近。',
  next_hypothesis: '检验更短的回看窗口',
  factors: [{factor_name: '五日动量', qlib_expression: '$close/Ref($close,5)-1'}],
}};
