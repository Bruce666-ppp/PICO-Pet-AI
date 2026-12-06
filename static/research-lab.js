(() => {
    const root = document.querySelector('#research-lab');
    if (!root) return;
    const find = id => root.querySelector('#' + id);
    const language = find('research-language');
    const question = find('research-question');
    const experiment = find('research-experiment');
    const status = find('research-status');
    const chinese = {
        'Survey Analysis & Data Provenance': '问卷分析与数据溯源',
        'Course questionnaire, synthetic targets and archived model evaluation.': '课程问卷、合成标签与模型评估档案。',
        Language: '语言',
        'Chinese (Simplified)': '简体中文',
        'Survey overview': '问卷概览',
        'This course sample describes the received responses. Public charts use grouped counts and omit individual answers.':
            '统计结果描述本次课程收到的回复。公开图表仅展示汇总数据，合并小样本类别。',
        'Questionnaire distributions': '问卷分布与对照',
        Question: '题目',
        'Selected categorical relationships': '所选类别变量的关联',
        'Bias-corrected Cramér’s V ranges from 0 to 1. These values describe association in each dataset.':
            '偏差校正 Cramér’s V 的取值为 0 至 1，用于描述各数据集中的类别关联。',
        'Data generation and evaluation': '数据生成与评估流程',
        'Experiment archive': '实验档案',
        'Experiment to display': '展示实验',
        'Survey-informed synthetic experiment': '问卷驱动合成实验',
        'Historical synthetic experiment': '历史合成实验',
        Reproducibility: '实验复现',
        'Data provenance': '数据溯源说明',
        'Reproduction commands': '实验复现命令',
        'Public distribution CSV': '公开分布 CSV',
    };
    let data;
    let failed = false;
    const tr = (en, zh) => language.value === 'zh' ? zh : en;
    const local = item => item['label_' + language.value];
    const fmt = value => value == null ? '—' : new Intl.NumberFormat(language.value === 'zh' ? 'zh-HK' : 'en-GB').format(value);
    const pct = value => value == null ? '—' : value.toFixed(1) + '%';
    const decimal = (value, digits = 4) => value == null ? '—' : value.toFixed(digits);

    function el(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function statsBlock(values) {
        const list = el('dl', undefined, 'research-stats');
        for (const [label, value] of values) {
            const item = el('div');
            item.append(el('dt', label), el('dd', value));
            list.append(item);
        }
        return list;
    }

    function makeTable(headers, rows) {
        const wrapper = el('div', undefined, 'research-table-wrap');
        const table = el('table', undefined, 'research-table');
        const header = el('thead');
        const trHead = el('tr');
        for (const value of headers) {
            const label = el('th', value);
            label.scope = 'col';
            trHead.append(label);
        }
        header.append(trHead);
        const body = el('tbody');
        for (const row of rows) {
            const line = el('tr');
            line.append(...row.map(value => el('td', value)));
            body.append(line);
        }
        table.append(header, body);
        wrapper.append(table);
        return wrapper;
    }

    function overview() {
        const survey = data.survey;
        const card = find('research-overview');
        card.replaceChildren(...statsBlock([
            [tr('Responses received', '收到回复'), fmt(survey.records_received)],
            [tr('Validated responses', '通过校验'), fmt(survey.records_accepted)],
            [tr('Questionnaire dimensions', '问卷维度'), fmt(survey.dimensions)],
            [tr('Preprocessing', '预处理'),
                survey.records_received === survey.records_accepted ?
                    tr('Validated', '已校验') : tr('Complete cases', '仅完整有效记录')],
        ]).children);
    }

    function progress(label, value, count, kind) {
        const group = el('div', undefined, 'research-bar-row ' + kind);
        const bar = document.createElement('progress');
        bar.max = 100;
        bar.value = value ?? 0;
        bar.setAttribute('aria-label', label + ' ' + pct(value));
        group.append(el('span', label), bar, el('span', fmt(count) + ' · ' + pct(value)));
        return group;
    }

    function distributions() {
        const survey = data.survey;
        const selected = survey.questions.find(item => item.id === question.value);
        const generated = data.experiments.survey_informed_v1;
        const compare = generated.distribution_comparison?.filter(row => row.question === selected.id);
        const observed = tr('Questionnaire', '问卷');
        const synthetic = tr('Synthetic', '合成');
        const unit = selected.unit === 'boolean' || selected.unit === 'level' || selected.unit === 'checkbox'
            ? '' : ' · ' + selected.unit;
        const info = tr('Counts and percentages use each dataset’s own denominator.', '频数和百分比按各自数据集的总数计算。');
        find('research-distribution-legend').textContent = info + unit;
        const bars = find('research-distribution');
        bars.replaceChildren();
        for (const group of selected.categories) {
            const series = el('div', undefined, 'research-series');
            const match = compare?.find(row => String(row.code) === String(group.code));
            series.append(el('strong', local(group)), progress(observed, group.pct, group.count, 'observed'));
            if (match) {
                series.append(progress(synthetic, match.synthetic_pct, match.synthetic_count, 'synthetic'));
                const suffix = tr(' percentage points', ' 个百分点');
                series.append(el('span', tr('Difference ', '差值 ') +
                    (match.difference_pp > 0 ? '+' : '') + decimal(match.difference_pp, 2) + suffix, 'small'));
            }
            bars.append(series);
        }
        const titles = new Map(survey.questions.map(q => [q.id, q['title_' + language.value]]));
        const observedV = survey.associations || [];
        const syntheticV = generated.validation?.synthetic_associations;
        find('research-associations').replaceChildren(makeTable(
            [tr('Survey dimensions', '问卷维度'), observed, synthetic],
            observedV.map((row, index) => [
                titles.get(row.x) + ' × ' + titles.get(row.y), decimal(row.cramers_v),
                decimal(syntheticV?.[index]?.cramers_v),
            ]),
        ));
    }

    function workflow() {
        const fresh = data.experiments.survey_informed_v1;
        const survey = data.survey;
        const count = n => n == null ? '' : fmt(n) + ' ';
        const rows = [
            [tr('Questionnaire responses', '问卷回复'), count(survey.records_received) + tr('course responses', '条课程回复')],
            [tr('Data cleaning', '数据清洗'), 'preprocessing_report.json'],
            [tr('Feature mapping', '特征映射'), 'question_mapping.json'],
            [tr('Empirical distributions', '经验分布'), 'survey_statistics.json'],
            [tr('Survey-informed sampling', '问卷驱动抽样'), 'generate_survey_informed_dataset.py'],
            [count(fresh.users) + tr('synthetic profiles', '个合成档案'), 'profiles.csv'],
            [tr('Expert-system labels', '专家规则标注'), tr('Eligibility and noisy rule targets', '资格筛选与含噪规则标签')],
            [count(fresh.pairs) + tr('user–pet pairs', '条用户与宠物配对'), 'ratings.csv'],
            [tr('User-level splits', '按用户划分数据集'), 'train.csv · validation.csv · test.csv'],
            [tr('Model evaluation', '模型评估'), 'experiment_summary.json'],
        ];
        find('research-pipeline').replaceChildren(...rows.map(([heading, source]) => {
            const item = el('li');
            item.append(el('strong', heading), el('span', source, 'small'));
            return item;
        }));
    }

    function svgElement(tag, attrs) {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
        return node;
    }

    function figure(heading, note, points, compare, scores = false) {
        const card = el('figure', undefined, 'research-figure');
        card.append(el('figcaption', heading));
        const chart = svgElement('svg', {viewBox: '0 0 440 170', role: 'img', 'aria-label': heading});
        const ymax = scores ? 1 : Math.max(0.001, ...points.map(p => p[1]), ...compare.map(p => p[1]));
        const xmax = scores ? 1 : Math.max(1, ...points.map(p => p[0]));
        const x = value => 40 + value / xmax * 378;
        const y = value => 145 - value / ymax * 126;
        chart.append(svgElement('path', {d: 'M40 16V145H418', class: 'research-chart-axis'}));
        for (const v of [0, ymax / 2, ymax]) {
            const text = svgElement('text', {x: 35, y: y(v) + 4, 'text-anchor': 'end'});
            text.textContent = v.toFixed(2);
            chart.append(text);
        }
        const xLabel = svgElement('text', {x: 418, y: 162, 'text-anchor': 'end'});
        xLabel.textContent = scores ? tr('Reference label 1.0', '参考标签 1.0') : tr('Epoch ', '轮次 ') + xmax;
        chart.append(xLabel);
        const line = (series, className) => svgElement('polyline', {
            points: series.map(([horizontal, vertical]) => [x(horizontal), y(vertical)].join(',')).join(' '),
            class: className,
        });
        if (scores) {
            chart.append(line([[0, 0], [1, 1]], 'research-chart-reference'));
            for (const point of points) chart.append(svgElement('circle', {cx: x(point[0]), cy: y(point[1]), r: 3, class: 'research-chart-point'}));
        } else {
            chart.append(line(points, 'research-chart-line'), line(compare, 'research-chart-validation'));
        }
        card.append(chart, el('p', note, 'small'));
        return card;
    }

    function experimentPanel() {
        const selected = data.experiments[experiment.value];
        const archive = find('research-experiment-data');
        const repro = find('research-reproducibility');
        archive.replaceChildren();
        repro.replaceChildren();
        if (selected.status !== 'completed') {
            archive.append(el('p', tr('This experiment is pending.', '此实验尚未完成。'), 'small'));
            return;
        }
        const historical = selected.experiment_id === 'historical_v2';
        const m = selected.metrics;
        const source = historical ? tr('Developer-defined distributions and scenarios', '开发者设定分布和场景')
            : tr('Verified questionnaire categories with smoothed conditional sampling', '原问卷类别与平滑条件抽样');
        const paragraph = historical
            ? tr('The ninth archived record is a zero-score Naylong placeholder.', '历史档案含第九个零分奶龙占位类别。')
            : tr('Open-ended bands use documented sampling caps. The synthetic profiles add no independent survey evidence.',
                 '开放区间采用已记录的抽样上限。合成档案不会增加独立的实证样本。');
        archive.append(el('p', source + '. ' + paragraph, 'small'),
            statsBlock([[tr('Synthetic users', '合成用户'), fmt(selected.users)],
                        [tr('User–pet pairs', '用户与宠物配对'), fmt(selected.pairs)],
                        [tr('Eligible test pairs', '合格测试配对'), fmt(m.eligible_test_rows)],
                        [tr('Rankable test users', '可计算排名的测试用户'), fmt(m.model_ranking.rankable_users)]]),
            makeTable([tr('Test metric', '测试指标'), 'MLP', tr('Expert system', '专家系统')], [
                ['MSE', decimal(m.model_mse, 6), decimal(m.rule_mse, 6)],
                [tr('Eligible-pair MSE', '合格配对 MSE'), decimal(m.eligible_model_mse, 6), decimal(m.eligible_rule_mse, 6)],
                ['NDCG@3', decimal(m.model_ranking.ndcg_at_3), decimal(m.rule_ranking.ndcg_at_3)],
            ]));
        const charts = el('div', undefined, 'research-charts');
        charts.append(figure(tr('Training and validation loss', '训练与验证损失'),
            tr('Blue · training. Orange · validation.', '蓝色为训练损失，橙色为验证损失。'),
            selected.loss.map(r => [r.epoch, r.train_bce]), selected.loss.map(r => [r.epoch, r.val_bce])));
        const points = historical ? selected.prediction_sample.map(r => [r.label, r.prediction])
            : selected.prediction_bins.map(r => [r.mean_reference, r.mean_prediction]);
        charts.append(figure(tr('Predicted and reference scores', '预测分与参考分'),
            historical ? tr('Archived eligible-pair sample.', '历史合格配对样本。')
                : tr('Mean prediction and reference label within each eligible score band.', '各合格分数区间的预测分和参考分均值。'),
            points, [], true));
        archive.append(charts);
        const outcomes = el('details', undefined, 'research-detail');
        outcomes.append(el('summary', tr('Scenario results', '场景结果')));
        outcomes.append(makeTable([tr('Scenario', '场景'), tr('Eligible real pets', '合格真实宠物')],
            selected.scenarios.map(row => historical ? [row.scenario, decimal(row.mean_eligible, 2)]
                : [row['name_' + language.value], fmt(row.eligible)])));
        archive.append(outcomes, el('p',
            tr('Evaluation measures agreement with synthetic rule targets. The selected archive is for viewing only.',
               '评估衡量模型与合成规则标签的一致性。选择实验档案仅改变展示。'), 'small'));
        const cfg = selected.training_config;
        repro.append(statsBlock([[tr('Dataset version', '数据版本'), selected.dataset_version],
                                 [tr('Generation seed', '生成种子'), fmt(selected.generation_seed)],
                                 [tr('Split seed', '划分种子'), fmt(selected.split_seed)],
                                 [tr('Training seed', '训练种子'), fmt(selected.training_seed)]]));
        repro.append(el('p', 'MLP ' + cfg.architecture.join(' → ') + ' · ' +
            tr('Best epoch ', '最佳轮次 ') + fmt(m.best_epoch) + '/' + fmt(m.epochs_completed), 'small'));
        if (cfg.optimizer) repro.append(el('p', cfg.optimizer + ' · ' + cfg.loss +
            ' · ' + tr('Batch ', '批大小 ') + cfg.batch_size + ' · LR ' + cfg.learning_rate, 'small'));
        for (const [name, digest] of [[tr('Ratings SHA-256', '配对数据 SHA-256'), selected.dataset_sha256],
                                       [tr('Weights SHA-256', '权重 SHA-256'), selected.weights_sha256],
                                       [tr('Codebook SHA-256', '问卷码表 SHA-256'), selected.mapping_sha256]]) {
            if (digest) {
                const item = el('p', name + ' ', 'research-checksum small');
                item.append(el('code', digest));
                repro.append(item);
            }
        }
    }

    function render() {
        root.lang = language.value === 'zh' ? 'zh-Hans' : 'en-GB';
        for (const node of root.querySelectorAll('[data-en]')) {
            node.textContent = tr(node.dataset.en, chinese[node.dataset.en] || node.dataset.en);
        }
        if (!data?.survey) {
            status.hidden = false;
            status.textContent = failed ? tr('Research data could not be loaded.', '暂时无法加载研究数据。')
                : data ? tr('Survey analysis is pending.', '问卷分析尚未完成。')
                    : tr('Loading research data…', '正在加载研究数据…');
            return;
        }
        status.hidden = true;
        find('research-content').hidden = false;
        const selection = question.value;
        question.replaceChildren(...data.survey.questions.map(item => {
            const option = el('option', item.id + ' · ' + item['title_' + language.value]);
            option.value = item.id;
            return option;
        }));
        if (selection) question.value = selection;
        overview();
        distributions();
        workflow();
        experimentPanel();
    }

    language.addEventListener('change', render);
    question.addEventListener('change', distributions);
    experiment.addEventListener('change', experimentPanel);
    fetch(root.dataset.researchUrl)
        .then(response => {
            if (!response.ok) throw new Error('Research data unavailable');
            return response.json();
        })
        .then(result => { data = result; render(); })
        .catch(() => { data = null; failed = true; render(); });
})();
