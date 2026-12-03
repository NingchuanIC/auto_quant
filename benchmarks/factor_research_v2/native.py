"""Pinned RD-Agent Qlib transport for Windows Conda."""
import os
from pathlib import Path
import subprocess
import sys
from contextlib import contextmanager

import yaml

from .common import RD_COMMIT as COMMIT, RD_SOURCE as RD

TEMPLATE = 'rdagent/scenarios/qlib/experiment/factor_template'


def pinned(*args):
    return subprocess.check_output(['git','-c','safe.directory='+RD.as_posix(),'-C',str(RD),*args])


@contextmanager
def native_transport(path, data, threads, workers, seed):
    from rdagent.scenarios.qlib.experiment import workspace
    from rdagent.utils.env import QlibCondaEnv, QlibCondaConf

    class NativeConf(QlibCondaConf):
        # The launcher already selected its interpreter via conda run.
        def change_bin_path(self, **kwargs):
            self.bin_path = str(Path(sys.executable).parent)
            return self

    class NativeEnv(QlibCondaEnv):
        def prepare(self):
            if os.name != 'nt':
                raise ValueError('Windows interpreter required.')

        def check_output(self, entry, local_path, env):
            directory = Path(local_path).resolve(strict=True)
            if env or directory.parent != path:
                raise ValueError('Unexpected native factor workspace or environment override.')
            templates = {f'qrun benchmark-{name}':name for name in ('conf_baseline.yaml','conf_combined_factors.yaml')}
            if entry in templates:
                name = templates[entry]
                config = yaml.safe_load(pinned('show',f'{COMMIT}:{TEMPLATE}/{name}'))
                tracking = directory/'mlruns'
                from app.integrations.qlib.recorder_store import ensure_experiment
                ensure_experiment(tracking,'workflow')
                config['qlib_init'].update(provider_uri=str(data),kernels=workers,expression_cache=None,dataset_cache=None,
                    exp_manager={'class':'MLflowExpManager','module_path':'qlib.workflow.expm',
                                 'kwargs':{'uri':tracking.as_uri(),'default_exp_name':'workflow'}})
                config['data_handler_config']['end_time']='2020-08-01'
                kwargs = config['task']['model']['kwargs']
                kwargs.update(seed=seed, num_threads=threads, device_type='cpu')
                (directory/'native.yaml').write_text(yaml.safe_dump(config),encoding='utf-8')
                cmd = ['-c',"from qlib.cli.run import workflow; workflow('native.yaml')"]
            elif entry == 'python read_exp_res.py':
                (directory/'read_exp_res.py').write_bytes(pinned('show',f'{COMMIT}:{TEMPLATE}/read_exp_res.py'))
                cmd = ['-c', "import functools, qlib, runpy, yaml; "
                       "settings=yaml.safe_load(open('native.yaml', encoding='utf8'))['qlib_init']; "
                       "qlib.init=functools.partial(qlib.init, **settings); runpy.run_path('read_exp_res.py')"]
            else:
                raise ValueError('Only pinned Qlib training and result extraction can run natively.')
            log = directory/('qrun.log' if entry.startswith('qrun ') else 'read-results.log')
            with log.open('ab') as stream:
                subprocess.run([sys.executable,'-s','-P','-X','utf8','-u',*cmd],cwd=directory,check=True,
                               stdout=stream,stderr=subprocess.STDOUT)
            return log.read_text(encoding='utf-8',errors='replace')

    original_env, original_conf = workspace.QlibCondaEnv, workspace.QlibCondaConf
    workspace.QlibCondaEnv, workspace.QlibCondaConf = NativeEnv, NativeConf
    try:
        yield
    finally:
        workspace.QlibCondaEnv, workspace.QlibCondaConf = original_env, original_conf
