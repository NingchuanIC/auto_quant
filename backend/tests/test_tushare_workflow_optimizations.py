"""Unit tests for Tushare 1-year dataset integration and end-to-end workflow optimizations."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.contracts.base import ExecutionContext
from app.contracts.research import DataRequirement, PreparationInput, PreparationSettings
from app.integrations.qlib.preparation import canonical, metadata_kind, requested_benchmark
from app.llm.deepseek_network import _parse_dns_a_records
from app.llm.gateway import LLMGateway, LLMResponse
from app.core.events import InMemoryEventBus
from app.modules.hypothesis.settings_llm import parse_experiment_settings
from app.modules.preparation.settings import default_preparation_settings
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ResearchError
from app.research_v2.stages.preparation.stage import PreparationOptions, preparation_preflight
from app.research_v2.stages.reflection.stage import ReflectionOptions, reflection_preflight


class TushareWorkflowOptimizationsTest(unittest.IsolatedAsyncioTestCase):
    def test_canonical_resolves_parenthesized_and_prefixed_catalog_fields(self):
        fake_catalog = [
            {'name': 'turnover_rate', 'aliases': ['换手率', '日换手率']},
            {'name': 'pb', 'aliases': ['市净率', 'PB']},
            {'name': 'dv_ttm', 'aliases': ['股息率', '滚动股息率']},
        ]
        with patch('app.integrations.qlib.preparation.load_catalog', return_value=fake_catalog):
            self.assertEqual(canonical('日换手率 ($turnover_rate)', 'stock'), '$turnover_rate')
            self.assertEqual(canonical('市净率 (PB)', 'stock'), '$pb')
            self.assertEqual(canonical('$dv_ttm', 'stock'), '$dv_ttm')
            self.assertEqual(canonical('未知财务指标', 'stock'), '未知财务指标')

    def test_benchmark_metadata_kind_recognizes_index_benchmarks_without_guessing(self):
        self.assertEqual(metadata_kind('沪深300同期五日基准收益'), 'benchmark')
        self.assertEqual(requested_benchmark('沪深300同期五日基准收益'), 'SH000300')
        self.assertEqual(requested_benchmark('中证500基准收益率'), 'SH000905')
        self.assertEqual(requested_benchmark('市场基准指数行情'), 'ANY')
        self.assertIsNone(requested_benchmark('中证1000基准收益'))
        self.assertIsNone(metadata_kind('中证1000基准收益'))

    def test_default_preparation_settings_reads_manifest_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inst = root / 'qlib_cn' / 'instruments'
            inst.mkdir(parents=True)
            (inst / 'test250_manifest.json').write_text(json.dumps({
                'defaults': {
                    'train_start': '2025-11-21', 'train_end': '2026-06-10',
                    'valid_start': '2026-06-11', 'valid_end': '2026-09-15',
                    'test_start': '2026-09-16', 'test_end': '2026-11-23',
                }
            }), encoding='utf-8')
            with patch('app.modules.preparation.settings.STOCK_DATA_ROOT', root):
                cfg = default_preparation_settings('stock', market='csi300')
                self.assertEqual(cfg.market, 'csi300')
                self.assertEqual(str(cfg.train_start), '2025-11-21')
                self.assertEqual(str(cfg.test_end), '2026-11-23')
            # Legacy class default remains unchanged for backward compatibility
            legacy = PreparationSettings()
            self.assertEqual(str(legacy.train_start), '2017-09-25')

    def test_preparation_preflight_rejects_out_of_calendar_dates_early(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cal = root / 'qlib_cn' / 'calendars'
            cal.mkdir(parents=True)
            (cal / 'day.txt').write_text('2025-08-01\n2026-11-24\n', encoding='utf-8')
            hyp_artifact = {
                'id': 'hyp-1',
                'type': 'StageHypothesis',
                'node_stage': 'hypothesis',
                'metadata': {'stage_input': {'context': {}}, 'stage_lineage': {'hypothesis': 'hyp-1'}, 'iteration': 1},
                'content': {
                    'hypothesis_id': 'iteration-1',
                    'hypothesis_description': '测试假设',
                    'rationale': '测试逻辑',
                    'formulas': [{'factor_id': 'f1', 'expression': '$close / Ref($close, 5) - 1', 'variables': {'$close': '收盘价'}, 'explanation': '5日动量'}],
                    'factor_specifications': [{
                        'factor_id': 'f1', 'factor_name': 'Mom5', 'description': '5日动量',
                        'hypothesis': '正向', 'qlib_expression': '$close / Ref($close, 5) - 1',
                        'required_fields': ['$close'], 'lookback_window': 5, 'implementation_type': 'QLIB_EXPRESSION',
                    }],
                    'required_variables': ['$close'],
                    'assumptions': ['测试前提'],
                    'expected_effect': '正向',
                    'experiment_settings': {'market': 'test250'},
                },
            }
            out_of_range = PreparationOptions(settings=PreparationSettings(
                market='test250', train_start='2017-09-25', train_end='2018-06-29',
                valid_start='2018-07-02', valid_end='2018-09-28', test_start='2018-10-08', test_end='2019-04-26',
            ))

            class DummyLibrary:
                def resolve(self, market, ids):
                    return [{'id': 'base:KMID', 'name': 'KMID', 'expression': '($close-$open)/$open', 'required_fields': ['$close', '$open']}]

            action = Action({'market': 'stock'}, [hyp_artifact], [], None)
            action.library = DummyLibrary()
            with patch('app.research_v2.stages.preparation.stage.STOCK_DATA_ROOT', root), \
                 patch('app.integrations.qlib.expressions.available_fields', return_value={'$close', '$open'}):
                with self.assertRaises(ResearchError) as ctx:
                    preparation_preflight(action, out_of_range)
                self.assertEqual(ctx.exception.code, 'INSUFFICIENT_COVERAGE')
                self.assertIn('2025-08-01', str(ctx.exception))

    def test_reflection_preflight_accepts_multiple_same_round_diagnostic_reports(self):
        ref = {'uri': 'qlib://exp/rec/file.pkl', 'kind': 'experiment', 'availability': 'existing'}
        hyp = {
            'id': 'hyp-1', 'type': 'StageHypothesis',
            'metadata': {'iteration': 1, 'stage_lineage': {'hypothesis': 'hyp-1'}, 'stage_input': {'context': {}}},
            'content': {
                'hypothesis_id': 'iteration-1', 'hypothesis_description': 'VWAP 溢价假设', 'rationale': '逻辑',
                'factor_specifications': [{
                    'factor_id': 'vwap_p', 'factor_name': 'VWAPPrem', 'description': 'VWAP溢价',
                    'hypothesis': '正向', 'qlib_expression': '$close / $vwap - 1',
                    'required_fields': ['$close', '$vwap'], 'lookback_window': 1, 'implementation_type': 'QLIB_EXPRESSION',
                }],
                'required_variables': ['$close', '$vwap'], 'assumptions': ['测试前提'],
                'expected_effect': '正向', 'experiment_settings': {},
            },
        }
        eval_art = {
            'id': 'eval-1', 'type': 'StageEvaluation', 'node_stage': 'evaluation',
            'metadata': {
                'iteration': 1,
                'stage_lineage': {'hypothesis': 'hyp-1', 'evaluation': 'eval-1'},
                'stage_input': {
                    'experiment': {
                        'execution_status': 'COMPLETED',
                        'experiment_ref': ref,
                        'recorder_ref': ref,
                        'model_artifact': ref,
                        'dataset_config_artifact': ref,
                        'prediction_artifact': ref,
                        'label_artifact': ref,
                        'group_results': [{'group': 'control'}, {'group': 'experiment'}],
                        'training_metadata': {'settings': {'market': 'csi500'}},
                    }
                },
            },
            'content': {
                'signal_analysis_results': {}, 'portfolio_analysis_results': {}, 'benchmark_comparison': {},
                'evaluation_artifacts': [], 'metadata': {}, 'warnings': [], 'evaluation_status': 'COMPLETED',
                'groups': [{'group': 'control', 'metrics': {'rank_ic': 0.01}}, {'group': 'experiment', 'metrics': {'rank_ic': 0.02}}],
            },
        }
        diag_corr = {
            'id': 'rep-corr', 'type': 'StageReport',
            'metadata': {'iteration': 1, 'stage_lineage': {'hypothesis': 'hyp-1'}},
            'content': {'status': 'complete', 'summary': '低相关', 'split': 'validation', 'sample_purpose': 'iteration', 'method': '相关性'},
        }
        diag_orth = {
            'id': 'rep-orth', 'type': 'StageReport',
            'metadata': {'iteration': 1, 'stage_lineage': {'hypothesis': 'hyp-1'}},
            'content': {'status': 'complete', 'summary': '正交残差有效', 'split': 'validation', 'sample_purpose': 'iteration', 'method': '正交化'},
        }
        action = Action({'market': 'stock'}, [hyp, eval_art, diag_corr, diag_orth], [], None, research_question='复盘首轮结果')
        reflection_preflight(action, ReflectionOptions())
        stage_inp = action.metadata['stage_input']
        self.assertEqual(len(stage_inp['aggregate_sections']), 2)
        self.assertEqual(len(stage_inp['experiment_history']), 2)

    async def test_settings_parser_ignores_downstream_workflow_stage_mentions(self):
        class FakeProvider:
            async def generate(self, req):
                assert '不属于本模块配置项' in req.system_prompt or '外层流程安排' in req.system_prompt
                return LLMResponse(
                    request_id=req.request_id, model='test',
                    response={
                        'experiment_settings': {'market': 'csi300', 'label_horizon_days': 5},
                        'model_interpretation': '默认 LightGBM',
                        'data_interpretation': '沪深300与5日标签',
                        'unsupported_requirements': [],
                    },
                )

        res = await parse_experiment_settings(
            LLMGateway(FakeProvider(), InMemoryEventBus()),
            '标的池 csi300，5日标签，后续验证期执行 stage.neutralization 行业中性化诊断',
            ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'),
            asset_type='stock',
        )
        self.assertEqual(res['experiment_settings'], {'market': 'csi300', 'label_horizon_days': 5})

    def test_factor_diagnostics_allows_same_experiment_evaluation_parent_for_validation_split(self):
        from app.research_v2.stages.factor_diagnostics import check_sources
        trained = {
            'id': 'exp-1', 'type': 'StageExperiment', 'node_stage': 'experiment', 'session_id': 'sess-1',
            'metadata': {'iteration': 1, 'stage_lineage': {'hypothesis': 'hyp-1', 'preparation': 'prep-1'}},
        }
        eval_parent_node = {
            'id': 'node-eval-1', 'capability_id': 'stage.evaluation', 'iteration': 1,
            'input_artifact_ids': ['exp-1'], 'output_artifact_ids': ['eval-1'],
        }
        other_iter_node = {
            'id': 'node-eval-2', 'capability_id': 'stage.evaluation', 'iteration': 2,
            'input_artifact_ids': ['exp-2'], 'output_artifact_ids': ['eval-2'],
        }
        ok_action = Action({'id': 'sess-1', 'market': 'stock'}, [trained], [eval_parent_node], None)
        res_trained, res_eval, lineage, iteration = check_sources(ok_action, 'validation')
        self.assertEqual(res_trained['id'], 'exp-1')
        self.assertIsNone(res_eval)
        self.assertEqual(iteration, 1)

        bad_action = Action({'id': 'sess-1', 'market': 'stock'}, [trained], [other_iter_node], None)
        with self.assertRaises(ResearchError) as ctx:
            check_sources(bad_action, 'validation')
        self.assertEqual(ctx.exception.code, 'INCOMPATIBLE_ARTIFACT')

    def test_dns_a_record_parser_filters_fake_ip_addresses(self):
        import struct, socket
        qname = b'\x03api\x08deepseek\x03com\x00'
        header = struct.pack('>HHHHHH', 0x5A3C, 0x8180, 1, 2, 0, 0)
        question = qname + struct.pack('>HH', 1, 1)
        ans_fake = b'\xc0\x0c' + struct.pack('>HHIH', 1, 1, 60, 4) + socket.inet_aton('198.18.0.55')
        ans_real = b'\xc0\x0c' + struct.pack('>HHIH', 1, 1, 60, 4) + socket.inet_aton('61.170.82.99')
        ips = _parse_dns_a_records(header + question + ans_fake + ans_real, len(question))
        self.assertEqual(ips, ['61.170.82.99'])


if __name__ == '__main__':
    unittest.main()
