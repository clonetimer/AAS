"""Build AAS's offline detector index from a local clonetimer/torch_like checkout.

Read the upstream model audit, anomaly diagnostic registrations and AutoML
baseline grid as data. No upstream code is imported. Repository names, paths
and capability tags come from torch_like (Apache-2.0, licenses/torch_like-LICENSE).
Chinese search terms, UI categories and verified AAS adapter IDs are added here.
The upstream NOTICE concerns the DeepState forecasting implementation only.
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
from pathlib import Path

REPOSITORY = 'clonetimer/torch_like'
PINNED_REVISION = '8d2916de81d003c398ebac3ef5ecff1487237583'
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / 'web/visualization/torch-like-detection-catalog.json'
ADAPTERS = {
    'CUSUMDetector': 'torch_like_cusum',
    'EWMADetector': 'torch_like_ewma',
    'PCASPEDetector': 'torch_like_pca_spe',
    'TranAD': 'torch_like_tranad',
    'USAD': 'torch_like_usad',
}
# Localized search metadata is keyed by the upstream registration ID.
DISPLAY = {
    'AnomalyTransformer': ('Anomaly Transformer · 注意力关联差异检测', ['注意力', '重构']),
    'CBAMTCNDetector': ('CBAM-TCN · 时序卷积预测误差检测', ['通道注意力', '时间注意力', '预测残差']),
    'CUSUMDetector': ('CUSUM · 累积和检测', ['累计和', '持续偏移', '漂移']),
    'DCDetector': ('DCDetector · 双注意力表征差异检测', ['时间注意力', '通道注意力', '重构']),
    'EWMADetector': ('EWMA · 渐进漂移检测', ['指数加权移动平均', '平滑']),
    'GDN': ('GDN · 传感器关联异常检测', ['Graph Deviation Network', '图神经网络', '图注意力']),
    'GlobalSTD': ('GlobalSTD · 分通道标准差基线', ['全局标准差', '标准化残差', '统计基线']),
    'IsolationForest': ('Isolation Forest · 逐通道窗口孤立森林', ['sklearn', '异常点']),
    'MEMTO': ('MEMTO · 记忆引导的时序重构', ['记忆模块', 'Transformer']),
    'MTADGAT': ('MTAD-GAT · 图注意力预测与重构检测', ['时序预测', '特征注意力', '时间注意力']),
    'OmniAnomaly': ('OmniAnomaly · 变分循环网络重构检测', ['循环神经网络', '变分推断', '隐变量']),
    'PCASPEDetector': ('PCA-SPE · 主成分残差检测', ['Q统计量', '主成分分析', '平方预测误差']),
    'PCAT2Detector': ('PCA-T² · 主成分空间偏离检测', ['PCA-T2', 'Hotelling T²', '霍特林', '主成分分析']),
    'RTDetector': ('RTDetector · 重构趋势检测', ['Transformer', '时序重构']),
    'SINDyDetector': ('SINDy · 动力学方程残差检测', ['STLSQ', '稀疏辨识', '非线性动力学', '导数残差']),
    'SklearnWindowAnomalyDetector': ('SklearnWindowAnomalyDetector · 窗口特征孤立森林', ['IsolationForest', 'sklearn']),
    'TranAD': ('TranAD · 时序重构检测', ['Transformer', '自条件', '两阶段']),
    'USAD': ('USAD · 双自编码器检测', ['无监督', '重构']),
    'ZScoreDetector': ('Z-Score · 标准分数检测', ['Z分数', '标准差']),
}


def make_entry(name, path, category, keywords=()):
    label, aliases = DISPLAY[name]
    entry = {'id': name, 'name': label, 'path': path, 'category': category,
             'keywords': list(dict.fromkeys([*keywords, *aliases]))}
    if name in ADAPTERS:
        entry['adapter'] = ADAPTERS[name]
    return entry


def diagnostic_names(function, name_expr):
    if isinstance(name_expr, ast.Constant):
        return [name_expr.value]
    # Statistical and PCA registries construct one spec per (name, factory).
    for loop in ast.walk(function):
        if (isinstance(loop, ast.For) and isinstance(loop.target, ast.Tuple)
                and isinstance(name_expr, ast.Name) and isinstance(loop.target.elts[0], ast.Name)
                and loop.target.elts[0].id == name_expr.id and isinstance(loop.iter, ast.Tuple)):
            return [ast.literal_eval(pair.elts[0]) for pair in loop.iter.elts]
    raise ValueError(f'Unsupported diagnostic registration in {function.name}')


def diagnostic_entries(source):
    for path in (source / 'torch_like/diagnostics').glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for function in tree.body:
            if not isinstance(function, ast.FunctionDef) or not function.name.startswith('register_'):
                continue
            for call in ast.walk(function):
                if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id == 'DiagnosticAlgorithmSpec'):
                    continue
                fields = {kw.arg: kw.value for kw in call.keywords}
                if ast.literal_eval(fields['task']) != 'anomaly_detection':
                    continue
                backend = ast.literal_eval(fields['backend'])
                category = {'statistical': '统计诊断', 'sklearn': '机器学习诊断'}[backend]
                for name in diagnostic_names(function, fields['name']):
                    yield make_entry(name, path.relative_to(source).as_posix(), category, [backend])


def build_catalog(source):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(source), *args], text=True).strip()

    if git('rev-parse', 'HEAD') != PINNED_REVISION or git('status', '--porcelain'):
        raise ValueError(f'Expected a clean {REPOSITORY} checkout at {PINNED_REVISION}')
    audit = json.loads((source / 'governance/model_catalog_audit.json').read_text(encoding='utf-8'))
    entries = list(diagnostic_entries(source))
    for model in audit['models']:
        if model['domain'] == 'detection':
            module = model['class_path'].rsplit('.', 1)[0]
            entries.append(make_entry(model['name'], module.replace('.', '/') + '.py', '深度学习检测',
                                      [model['family'], *model['supports']]))
    baseline_registry = source / 'torch_like/automl/anomaly_catalog.py'
    assignments = ast.parse(baseline_registry.read_text(encoding='utf-8')).body
    grid = next(node.value for node in assignments if isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name) and node.target.id == 'ANOMALY_BASELINE_GRIDS')
    for name in ast.literal_eval(grid):
        entries.append(make_entry(name, 'torch_like/automl/anomaly_backend.py', 'AutoML 检测基线'))
    names = {entry['id'] for entry in entries}
    if len(names) != len(entries) or ADAPTERS.keys() - names:
        raise ValueError('Duplicate upstream IDs or missing AAS adapter targets')
    for entry in entries:
        if not (source / entry['path']).is_file():
            raise ValueError(f"Missing upstream source for {entry['id']}: {entry['path']}")
    return entries


def render_catalog(entries):
    catalog = {'repository': REPOSITORY, 'revision': PINNED_REVISION,
               'algorithms': sorted(entries, key=lambda entry: entry['id'].casefold())}
    return json.dumps(catalog, ensure_ascii=False, indent=2) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path, help='Local pinned torch_like checkout')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        catalog = render_catalog(build_catalog(args.source))
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')
    args.output.write_bytes(catalog.encode('utf-8'))


if __name__ == '__main__':
    main()
