"""Evaluation exports and plots. Blank numeric cells represent unavailable denominators."""
from pathlib import Path
from time import perf_counter

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd

from workflows.agent_runner import save


def write_outputs(root,day,real,results,comparison,sensitivity,source,ablation,routes,citation,
                  information,runtime,cost,timings,restored,hashes,elapsed):
    start=perf_counter()
    root=Path(root)
    out=root/'outputs/evaluation/performance'/day
    tables={
        'real_case_analysis':real,'baseline_comparison':comparison,'synthetic_case_results':results,
        'article_selection_sensitivity':sensitivity,'source_independence_experiment':source,
        'ablation_results':ablation,'routing_evaluation':routes,'citation_evaluation':citation,
        'information_coverage':information,'runtime_comparison':runtime,'api_cost_summary':cost,
        'runtime_node_details':timings,'recovery_evaluation':restored,
    }
    for name,table in tables.items():
        pd.DataFrame(table).to_csv(out/(name+'.csv'),index=False,encoding='utf-8-sig')
    figures=[]
    def plot(name,data,title,ylabel,kind='bar'):
        ax=data.plot(kind=kind,figsize=(9,4.7),rot=15)
        ax.set_title(title)
        ax.set_ylabel(ylabel)
        ax.figure.tight_layout()
        ax.figure.savefig(out/(name+'.png'),dpi=145)
        plt.close(ax.figure)
        figures.append(name+'.png')

    means=comparison.pivot(index='method',columns='metric',values='mean')
    plot('method_comparison',means[['evidence_support_rate','information_coverage']],
         'Synthetic fixtures | shared Korean template','Mean per eligible case')
    r=real.iloc[0]
    plot('real_filtering',pd.Series({'Input patterns':r.input_statements,'Atomic records':r.atomic_records,
         'Single-source records':r.single_source,'Unique brief statement':r.unique_brief_statements}),
         'Archived real event | records through each phase','Count')
    plot('real_sources',pd.Series({'Publishers':r.media,'AP republications':r.wire_republication,
         'Confirmed independent origins':r.confirmed_independent_origins}),
         'Archived real event | publisher and origin counts','Count')
    plot('republication',source.pivot(index='article_count',columns='method',values='source_count'),
         'Synthetic fixtures | copies of one information origin','Counted sources','line')
    plot('ablation',ablation.groupby('method')[['duplicate_overcount','unsupported_added','incorrect_attribution']].sum(),
         'Synthetic fixtures | errors when disabling one component','Error count')
    plot('routing',routes[['matches']].assign(result=routes.matches.map({True:'Match',False:'Mismatch'}))
         .result.value_counts().reindex(['Match','Mismatch'],fill_value=0),
         'Synthetic fixtures | first eligible graph branch','Cases')
    plot('citations_and_preservation',means[['citation_coverage','attribution_preservation_rate','information_coverage']],
         'Synthetic fixtures | valid IDs, attribution and retained content','Mean per eligible case')
    plot('runtime',pd.DataFrame(runtime).set_index('mode').seconds,
         'Archived Phase 10 | runtimes with different workloads','Seconds')
    plot('api_usage',pd.DataFrame(cost).set_index('mode')[['openai_input_tokens','openai_output_tokens']],
         'Archived Phase 10 | OpenAI synthetic request usage','OpenAI tokens')
    plot('api_cost',pd.DataFrame(cost).set_index('mode').openai_cost_usd_estimate,
         'Archived Phase 10 | estimated OpenAI cost','USD')
    fixture_count=int(routes.shape[0])
    proposed=results[results.method=='proposed']
    plot('summary',pd.Series({'Routing matches':int(routes.matches.sum()),
         'Verification label matches':int(proposed.verification_status_matches.sum()),
         'Generation level matches':int(proposed.generation_level_matches.sum())}),
         f'Synthetic fixtures | matched expectations out of {fixture_count}','Cases')
    safe_stats=comparison.astype(object).where(comparison.notna(),None).to_dict('records')
    summary={'scope':'offline_structured_fixture_benchmark','fixture_count':fixture_count,'gold_hashes':hashes,
             'routing_accuracy':float(routes.matches.mean()),'verification_label_matches':int(proposed.verification_status_matches.sum()),
             'generation_level_matches':int(proposed.generation_level_matches.sum()),'method_metrics':safe_stats,
             'real_metrics_scope':'archived_rule_checks_no_semantic_gold','phase11_api_calls':0,
             'figures':figures,'restored_backends':restored['backend'].tolist(),
             'elapsed_seconds':round(elapsed+perf_counter()-start,3)}
    save(out/'final_evaluation_summary.json',summary)
    save(root/'outputs/logs'/f'performance_evaluation_{day}.json',summary)
    return {k:v for k,v in summary.items() if k!='method_metrics'}
