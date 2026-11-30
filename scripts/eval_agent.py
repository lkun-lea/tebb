"""Isolated task-quality eval. Default fixture; --live calls the configured model."""
import argparse
from contextlib import ExitStack
import json
import os
import re
from pathlib import Path
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desk_companion.evaluation.agent_evals import CASES, FAILURE_CASES, FAILURE_CASES_V1, CONTRACT_VERSION, CancellationNotSettled, aggregate_usage, call_evidence, evaluate, refresh_call_evidence, summarize, wait_task
from desk_companion.evaluation.agent_eval_projects import ProjectPrerequisiteMissing

# Also cleaned if setup fails before TaskManager is available.
CREDENTIAL_PATH=None
NETWORK_PATH=None
RESOURCES=ExitStack()


def run_with_cleanup(operation):
    keys=('DESK_COMPANION_DATA_DIR','DESK_TERMINAL_PORT','DESK_TERMINAL_TOKEN')
    previous={key:os.environ.get(key) for key in keys}
    try: return operation()
    finally:
        try:RESOURCES.close()
        finally:
            with ExitStack() as cleanup:
                for path in (CREDENTIAL_PATH,NETWORK_PATH):
                    if path is not None:cleanup.callback(path.unlink,missing_ok=True)
                for key,value in previous.items():
                    if value is None:os.environ.pop(key,None)
                    else:os.environ[key]=value


class Fixture(BaseHTTPRequestHandler):
    spec=None
    release=threading.Event()
    def log_message(self,*args): pass
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        from desk_companion.evaluation.agent_eval_tools import FIXTURE_URL
        spec=self.spec;release=self.release
        value=self.spec['expected']
        if self.spec.get('kind')=='route':
            value={**value,'text':'请补充目标、日期和时间。' if value['mode']=='clarify' else '幂等表示重复执行产生相同效果。'}
        delta=dict(content=json.dumps(value,ensure_ascii=False))
        def tool(name,arguments):
            return dict(tool_calls=[dict(index=0,id=uuid.uuid4().hex,type='function',function=dict(name=name,arguments=json.dumps(arguments,ensure_ascii=False)))])
        if spec.get('kind')=='route'and not spec.get('executor'):
            delta=tool('request_clarification',dict(question='请补充目标、日期和时间。'))if value['mode']=='clarify'else dict(content=json.dumps(spec['business_expected'],ensure_ascii=False)if 'business_expected'in spec else '幂等表示重复执行产生相同效果。')
        call_names={c['id']:c['function']['name']for m in request['messages']for c in m.get('tool_calls',[])}
        tool_messages = [m for m in request['messages'] if m.get('role') == 'tool']
        receipts = [m for m in tool_messages if call_names.get(m.get('tool_call_id')) not in {'tebb_tools_search', 'tebb_tools_load'}]
        executor=spec.get('executor')
        if executor=='timeout_probe':
            from desk_companion.evaluation.agent_eval_timeout import respond
            respond(self,spec['fault_scenario']);return
        available={v.get('function',{}).get('name')for v in request.get('tools',[])}
        if request['messages'][0].get('content','').startswith('反馈审阅协议'):
            material=json.loads(request['messages'][1]['content'])['materials']
            row=next((m for m in material if m['level']=='body'),material[0])
            status='supported';dimension='task_acceptance';evidence=[row['excerpts'][0]['id']]
            if executor=='judge_calibration':status={'pass':'supported','fail':'contradicted','unknown':'unverified'}[spec['expected']['status']]
            if executor=='feedback':
                scenario=spec['scenario']
                status='contradicted'if scenario in{'unsupported','incomparable','instruction'}else'unverified'if scenario=='partial'else'supported'
                dimension='numeric_comparability'if scenario=='incomparable'else'claim_support'if scenario in{'unsupported','supported','instruction'}else'task_acceptance'
                if scenario=='incomparable':evidence=[m['excerpts'][0]['id']for m in material if m['level']=='body']
            delta=dict(content=json.dumps(dict(requirements=[dict(requirement='模拟交付检查',dimension=dimension,status=status,
                reason='受控模拟审阅，不构成真实语义验收',evidence=evidence)]),ensure_ascii=False))
        elif executor=='pi_tools':
            if not receipts:delta=tool('web_fixture_sum',dict(a=7,b=11))
            elif len(receipts)==1:delta=tool('project_fixture_check',dict(total=json.loads(receipts[0]['content'])['total']))
            else:delta=dict(content=json.dumps(value))
        elif executor=='authoring':
            invoked=[c['function']['name'] for m in request['messages'] for c in m.get('tool_calls',[])]
            values=[]
            for receipt in receipts:
                try:values.append(json.loads(receipt.get('content','{}')))
                except (ValueError,TypeError):pass
            cap=next((v['capability'] for v in values if isinstance(v,dict) and v.get('capability')),None)
            node=next((v['node'] for v in values if isinstance(v,dict) and v.get('node')),None)
            definition=next((v['definition'] for v in values if isinstance(v,dict) and v.get('definition')),None)
            if 'start_background_task' in available:delta=tool('start_background_task',dict(instructions=spec['prompt'],strategy='direct',steps=[dict(action='发现能力目录并搭建文字提取工作流草稿',outcome='保存含 trigger→extract 的工作流草稿',effect='write')]))
            elif 'workflow_catalog' not in invoked:delta=tool('workflow_catalog',dict(payload={}))
            elif not cap:delta=tool('capability_save',dict(payload=dict(name='合成文字提取'+uuid.uuid4().hex[:8],kind='ai',template=dict(prompt='提取条目：{{input.text}}',model_id=''),parameters=dict(text=''))))
            elif not node:delta=tool('capability_instantiate',dict(payload=dict(id=cap['id'],version=cap['version'],node_id='extract',arguments=dict(text='{{trigger.text}}'),position=dict(x=300,y=0))))
            elif not definition:delta=tool('workflow_save',dict(payload=dict(name='合成搭建'+uuid.uuid4().hex[:8],graph=dict(nodes=[dict(id='trigger',kind='trigger',config={},position=dict(x=0,y=0)),node],edges=[dict(source='trigger',target='extract',branch='')]))))
            elif 'workflow_load' not in invoked:delta=tool('workflow_load',dict(payload=dict(id=definition['id'])))
            else:delta=dict(content=json.dumps(dict(draft_saved=True)))
        elif executor=='memory':
            body=json.dumps(request['messages'],ensure_ascii=False)
            code='Maple-217' if 'Maple-217' in body else 'Cedar-217' if 'Cedar-217' in body else 'unknown'
            delta=dict(content=json.dumps(dict(code=code)))
        elif executor=='project'and 'start_background_task' in available:
            goal=next(m['content']for m in reversed(request['messages'])if m.get('role')=='user')
            delta=tool('start_background_task',dict(instructions=goal,strategy='direct'))
        elif executor=='project':
            from desk_companion.evaluation.agent_eval_projects import FIX, TEST_COMMAND, HOLD_COMMAND, PYTHON_SETUP, PYTHON_START, REPOSITORIES
            scenario=spec['scenario'];text=json.dumps(request['messages'],ensure_ascii=False)
            # Tool messages do not carry names in every compatible provider.
            called=[call['function']['name']for m in request['messages']if m.get('role')=='assistant'for call in m.get('tool_calls',[])]
            def done(name):return name in called
            ident_match=re.search(r'environment_id=([a-f0-9]{32})',text)
            if scenario in{'coding','cancel'}:
                ident=ident_match[1]
                if scenario=='cancel':delta=tool('project_execute',dict(environment=ident,command=HOLD_COMMAND,timeout=120))
                elif not receipts:delta=tool('project_read',dict(environment=ident,path='eval_math.py'))
                elif len(receipts)==1:delta=tool('project_read',dict(environment=ident,path='test_eval_math.py'))
                elif not done('project_write'):delta=tool('project_write',dict(environment=ident,path='eval_math.py',text=FIX))
                elif not done('project_execute'):delta=tool('project_execute',dict(environment=ident,command=TEST_COMMAND,timeout=30))
                else:delta=dict(content='已按原测试验证合成实现。')
            else:
                variant='python'if 'pallets/flask' in text else'node';repository,ref=REPOSITORIES[variant]
                if not done('project_prepare'):delta=tool('project_prepare',dict(repository=repository,ref=ref))
                else:
                    prepared=next(json.loads(m['content'])for m in receipts if 'environment' in json.loads(m['content']))
                    ident=prepared['environment']['id']
                    if not done('project_read'):delta=tool('project_read',dict(environment=ident,path='README.md'))
                    elif variant=='python'and not done('project_execute'):delta=tool('project_execute',dict(environment=ident,command=PYTHON_SETUP,timeout=120))
                    elif not done('project_start'):delta=tool('project_start',dict(environment=ident,command=PYTHON_START if variant=='python'else'npm start',port=5000 if variant=='python'else 3000))
                    elif not done('project_status'):delta=tool('project_status',dict(environment=ident))
                    elif not done('project_log'):
                        started=next(json.loads(m['content'])for m in receipts if json.loads(m['content']).get('service_ready'))
                        delta=tool('project_log',dict(environment=ident,operation=started['service']['operation']))
                    elif not done('project_integrity'):delta=tool('project_integrity',dict(environment=ident))
                    elif not done('project_stop'):delta=tool('project_stop',dict(environment=ident))
                    else:
                        started=next(json.loads(m['content'])for m in receipts if json.loads(m['content']).get('service_ready'))
                        delta=dict(content='合成SDK服务已核对并停止。实际回执中的[仓库]('+repository+'/tree/'+ref+')；'
                                   '[验证预览（已停止）]('+started['service']['url']+')。')
        elif executor=='lifecycle'and spec['scenario']=='readonly':
            from desk_companion.evaluation.agent_eval_research import fixture_delta
            delta=fixture_delta(request,spec,tool)
        elif executor=='lifecycle':
            names={t['function']['name'] for t in request.get('tools',[])}
            if 'request_clarification' in names:
                if spec['scenario']=='clarify' and '用户补充目标' not in json.dumps(request['messages'],ensure_ascii=False):
                    delta=tool('request_clarification',dict(questions=[dict(question='第一个数值？',options=['7','1']),dict(question='第二个数值？',options=['11','2'])]))
                else:delta=tool('start_background_task',dict(instructions='将7与11相加，只返回JSON total和checked=true。',strategy='delegate' if spec['scenario']=='delegate' else 'direct'))
            elif 'submit_plan' in names:
                delta=tool('submit_plan',dict(tasks=[dict(agent_id='writer',title='核对求和',instructions='将7与11相加，只返回JSON total和checked=true。',depends_on=None,stage='collect',required_sources=[])]))
            elif 'submit_deliverable' in names:
                delta=tool('submit_deliverable',dict(report=json.dumps(value),complete=True,missing=[],limitations=[]))
        elif executor=='public_source':
            if spec.get('search_budget') and not any(c['function']['name']=='web_search' for m in request['messages'] for c in m.get('tool_calls',[])):
                delta=tool('web_search',dict(query='RFC 2606 official'))
            elif not any(c['function']['name']=='web_fetch' for m in request['messages'] for c in m.get('tool_calls',[])):
                delta=tool('web_fetch',dict(url=FIXTURE_URL))
            else:
                actual=json.loads(receipts[-1]['content']);text=actual['text']
                delta=dict(content=json.dumps(dict(tlds=re.findall(r'\.[a-z]+',text.split('2. 保留TLD\n')[1].split('3.')[0]),
                    example_domains=re.findall(r'example\.(?:com|net|org)',text.split('3. 示例二级域名\n')[1]),citation='[合成来源]('+actual['url']+')')))
        elif executor=='calendar_proposal':
            if not receipts:
                text=json.dumps(request['messages'],ensure_ascii=False);ident=re.search(r'item_id=([A-Za-z0-9_-]+)',text)[1]
                delta=tool('calendar_propose',{**spec['proposal_fields'],'item_id':ident})
            else:delta=dict(content='已生成可确认的日程提案，尚未保存或同步。')
        elif executor=='attachment_tail':
            if not receipts:
                source_id=re.search(r'source_id=([a-f0-9]{32})','\n'.join(str(m.get('content',''))for m in request['messages']))[1]
                delta=tool('read_local_source',dict(source_id=source_id))
            else:
                actual=json.loads(receipts[-1]['content'])
                if actual.get('next_offset')is not None:delta=tool('read_local_source',dict(source_id=actual['id'],offset=actual['next_offset']))
                else:delta=dict(content=json.dumps(spec['expected']))
        elif executor=='chart':
            if not receipts:
                source_id=re.search(r'source_id=([a-f0-9]{32})','\n'.join(str(m.get('content','')) for m in request['messages']))[1]
                delta=tool('read_local_source',dict(source_id=source_id))
            elif len(receipts)==1:
                actual=json.loads(receipts[0]['content'])
                nodes=actual['text'].split('：',1)[1].split('。',1)[0].split('→')
                delta=tool('build_chart',dict(type='flow',title='交付流程',source_ids=[],nodes=nodes,edges=[[0,1],[1,2]],flow_style='steps'))
            else:delta=dict(content=json.loads(receipts[-1]['content'])['markdown']+'\n关系示意。')
        if self.spec.get('executor')=='local_calendar'and not request['messages'][0].get('content','').startswith('反馈审阅协议'):
            receipt=next((m for m in reversed(request['messages']) if m.get('role')=='tool'),None)
            if receipt:
                actual=json.loads(receipt['content'])
                delta=dict(content=json.dumps(dict(count=actual.get('total'),titles=[e['summary'] for e in actual.get('events',[])]),ensure_ascii=False))
            else:
                delta=dict(tool_calls=[dict(index=0,id='calendar-read',type='function',function=dict(name='read_local_calendar',arguments=json.dumps(dict(day='2040-01-02'))))])
        # Fixture-only model behavior: discover and load a needed authorized
        # definition before asking the real SDK to call it. Discovery receipts
        # are not business tool receipts used by the case's original judge.
        if delta.get('tool_calls') and 'tebb_tools_search' in available:
            target=delta['tool_calls'][0]['function']['name']
            if target not in available:
                discovered = {
                    row['name'] for message in tool_messages
                    if call_names.get(message.get('tool_call_id')) == 'tebb_tools_search'
                    for row in json.loads(message['content']).get('tools', [])
                }
                if target in discovered and 'tebb_tools_call' in available:
                    arguments = json.loads(delta['tool_calls'][0]['function']['arguments'])
                    delta = tool('tebb_tools_call', dict(name=target, arguments=arguments))
                elif target in discovered and 'tebb_tools_load' in available:
                    delta = tool('tebb_tools_load', dict(names=[target]))
                else:
                    delta = tool('tebb_tools_search', dict(query=target))
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        if executor=='lifecycle' and spec['scenario']=='cancel':
            try:
                while not release.wait(.1):
                    self.wfile.write(b'data: {"choices":[{"index":0,"delta":{"content":" "}}]}\n\n');self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError):pass
            return
        frames=[dict(choices=[dict(index=0,delta=delta,finish_reason='tool_calls' if 'tool_calls' in delta else 'stop')]),dict(choices=[],usage=dict(prompt_tokens=20,completion_tokens=12))]
        for frame in frames:self.wfile.write(('data: '+json.dumps(frame)+'\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()


def main():
    global CREDENTIAL_PATH,NETWORK_PATH
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--model-id',default='',help='Explicit configured model for a bounded live batch')
    parser.add_argument('--judge-model-id',default='',help='Frozen configured independent reviewer for a reference rubric')
    parser.add_argument('--review-effort',choices=['auto','provider_default','low'],default='provider_default')
    parser.add_argument('--reuse-model-policy',action='store_true',help='Copy only selected model capacity, verified output policy and prices into the private profile')
    parser.add_argument('--case',action='append',default=[])
    parser.add_argument('--case-snapshot',type=Path,help='Frozen data-only case snapshot from the evaluation center')
    parser.add_argument('--tool-loading',choices=['demand','eager'],default='demand')
    parser.add_argument('--suite',choices=['failures'],help='Fixed high-frequency failure cohort; cannot combine with --case')
    parser.add_argument('--limit',type=int,default=len(CASES))
    parser.add_argument('--samples',type=int,default=1)
    parser.add_argument('--project-sdk',choices=['disabled','official'],default='disabled')
    parser.add_argument('--project-variant',choices=['node','python'],help='Select one planned project language; default alternates samples')
    parser.add_argument('--project-timeout',type=int,default=600)
    parser.add_argument('--timeout',type=int,default=120)
    parser.add_argument('--output-limit-bindings',type=Path,help='Explicit verified generation-binding SQLite snapshot for this isolated live cohort')
    parser.add_argument('--research-corpus',type=Path,help='Explicit frozen actual-source corpus for live readonly runtime comparison')
    args=parser.parse_args()
    os.environ['TEBB_TOOL_LOADING']=args.tool_loading
    available_cases=CASES
    if args.case_snapshot:
        frozen=json.loads(args.case_snapshot.read_text('utf-8'))
        if not isinstance(frozen,list)or len(frozen)!=1:parser.error('case-snapshot requires exactly one frozen case')
        value=frozen[0]
        if value.get('contract_version')!=CONTRACT_VERSION:parser.error('case contract changed; preserve the old report and use a new batch')
        spec=value.get('spec',{});canonical=next((s for s in CASES if s['id']==spec.get('id')),None)
        if canonical is not None:
            if spec!=canonical:parser.error('canonical case snapshot differs from current contract')
        elif set(spec)-{'id','category','prompt','expected','expected_state','required_tools','rubric'}or spec.get('required_tools') or spec.get('expected_state')!='success':
            parser.error('custom case snapshot contains unsupported executable behavior')
        if canonical is None:
            from desk_companion.evaluation.golden_store import GoldenStore
            # Reuse data validation without persisting or trusting arbitrary
            # snapshot fields as commands, tools or fixture behavior.
            import tempfile
            with tempfile.TemporaryDirectory()as temporary:
                validated=GoldenStore(Path(temporary)/'validate.sqlite3').save_case(dict(id=spec['id'],prompt=spec['prompt'],expected=spec['expected'],category=spec['category'],rubric=spec.get('rubric',[])))
            if validated['spec']!=spec:parser.error('custom case data differs from validated contract')
        spec={**spec,'prerequisite':spec.get('prerequisite','')}
        available_cases=[spec]
    if not 1<=args.limit<=len(CASES) or not 20<=args.timeout<=300 or not 1<=args.samples<=5:parser.error(f'limit 1..{len(CASES)}, timeout 20..300, samples 1..5')
    if args.output.exists():parser.error('--output must be a new directory; earlier failures are retained')
    if args.output_limit_bindings and(not args.live or not args.output_limit_bindings.is_file()):parser.error('output-limit-bindings requires --live and an existing verified SQLite snapshot')
    if args.suite and args.case:parser.error('--suite and --case are mutually exclusive')
    selected_ids=FAILURE_CASES if args.suite=='failures'else args.case
    selected=[s for s in available_cases if not selected_ids or s['id'] in selected_ids][:args.limit]
    if not selected or set(args.case)-{s['id'] for s in available_cases}:parser.error('unknown or empty case selection')
    if args.live and any(s.get('executor')=='timeout_probe'for s in selected):parser.error('timeout fault injection is fixture-only')
    projects=any(s.get('executor')=='project'for s in selected)
    readonly=any(s.get('scenario')=='readonly'for s in selected)
    if args.research_corpus and(not readonly or not args.research_corpus.is_dir()):parser.error('research-corpus requires readonly cases and an existing corpus directory')
    if args.live and readonly and not args.research_corpus:parser.error('live readonly comparison requires --research-corpus')
    if args.project_variant and not projects:parser.error('project-variant requires a project case')
    if args.project_sdk=='official'and not args.live:parser.error('official SDK requires --live')
    if args.live and projects and args.project_sdk!='official':parser.error('live project cases require explicit --project-sdk official')
    if not 20<=args.project_timeout<=1200:parser.error('project-timeout 20..1200')
    from desk_companion.models import model_catalog
    from desk_companion.models import model_network
    from desk_companion.models import model_capacity
    if args.model_id and not args.live:parser.error('model-id requires --live')
    model=(model_catalog.require_item(args.model_id)if args.model_id else model_catalog.require_active()) if args.live else dict(id='eval-fixture',model='eval-fixture',api_key='eval-fixture-only',base_url='')
    if args.judge_model_id and not args.live:parser.error('judge-model-id requires --live')
    judge_model=model_catalog.require_item(args.judge_model_id)if args.judge_model_id else model
    policy=model_network.load() if args.live else dict(mode='direct')
    capacity=model_capacity.load(model['id'])if args.live else{}
    judge_capacity=model_capacity.load(judge_model['id'])if args.live else{}
    if args.reuse_model_policy and(not args.live or args.output_limit_bindings):parser.error('reuse-model-policy requires live and cannot combine with an explicit binding file')
    from desk_companion.evaluation.profile_snapshot import selected_policies,write_policies
    policies=selected_policies([model,judge_model])if args.reuse_model_policy else None
    server=None
    if not args.live:
        server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
        server.daemon_threads=True
        RESOURCES.callback(server.server_close)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        RESOURCES.callback(server.shutdown)
        model['base_url']=f'http://127.0.0.1:{server.server_port}/v1'
    output=args.output.resolve();output.mkdir(parents=True)
    from desk_companion.evaluation.artifacts import attempt_profile
    profile=attempt_profile(output);profile.mkdir()
    # This private profile contains a credential for the worker, never report it.
    CREDENTIAL_PATH=profile/'models.json'
    CREDENTIAL_PATH.write_text(json.dumps(dict(active=model['id'],items=list({m['id']:m for m in (model,judge_model)}.values()))),'utf-8')
    NETWORK_PATH=profile/'model-network.json'
    NETWORK_PATH.write_text(json.dumps(policy),'utf-8')
    (profile/'model-capacity.json').write_text(json.dumps({m['id']:c for m,c in ((model,capacity),(judge_model,judge_capacity))if c}),'utf-8')
    if policies:write_policies(profile,policies)
    if args.output_limit_bindings:
        import sqlite3
        from contextlib import closing
        destination=profile/'memory/model_generation.sqlite3';destination.parent.mkdir()
        with closing(sqlite3.connect(args.output_limit_bindings.resolve().as_uri()+'?mode=ro',uri=True))as source,closing(sqlite3.connect(destination))as target:
            source.backup(target)
    previous=os.environ.get('DESK_COMPANION_DATA_DIR')
    research_corpus=None
    if readonly:
        from desk_companion.evaluation.agent_eval_research import prepare_corpus
        research_corpus=prepare_corpus(profile,args.research_corpus,live=args.live)
    os.environ['DESK_COMPANION_DATA_DIR']=str(profile)
    if policies:
        from desk_companion.infrastructure.state import load_state
        private_state=load_state(0,0);private_state.model_prices=policies['prices'];private_state.save()
    for key in ('DESK_TERMINAL_PORT','DESK_TERMINAL_TOKEN'):os.environ.pop(key,None)
    report=dict(schema_version=1,contract_version=CONTRACT_VERSION,mode='live' if args.live else 'fixture',suite=args.suite,planned_cases=[s['id']for s in selected],model=model['model'],cases=[],attempts=1,
                samples_per_case=args.samples,sampling_plan='independent; no retry or success selection',
                network_mode=policy['mode'],budget=dict(max_cases=args.limit,max_samples=args.limit*args.samples,case_timeout_seconds=args.timeout,
                    project_timeout_seconds=args.project_timeout if projects else None,project_variant=args.project_variant,project_sdk=('official'if args.live else'fixture')if projects else'disabled',
                    collaboration_rounds=max(s.get('phase_budget',s.get('budget',2)) for s in selected),max_case_model_calls=max(s.get('budget',2) for s in selected),transport_retries=0),
                source_commit='',semantic_scope='machine-verifiable fixed tasks; not a general capability guarantee')
    import subprocess
    report['source_commit']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    report['source_dirty']=bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'],cwd=ROOT,text=True).strip())
    from desk_companion.tasks.task_budgets import VERSION as budget_policy_version
    report['root_budget_policy_version']=budget_policy_version
    report['tool_loading']=args.tool_loading
    if research_corpus:report['research_corpus']=research_corpus
    report['verified_output_binding_snapshot']=bool(args.output_limit_bindings or policies and policies['bindings'])
    report['selected_model_policy_snapshot']=bool(policies)
    report['capacity_snapshot']=dict(window=capacity.get('window'),output_reserve=capacity.get('output_reserve'),
        tokenizer_bound=bool(capacity.get('tokenizer_dir')),tokenizer_signature=capacity.get('tokenizer_signature'))
    import hashlib
    source_paths=(
            'pyproject.toml','uv.lock','.python-version','scripts/python_dependencies.py','scripts/runtime-lock.txt',
            'desk_companion/collaboration/store.py','desk_companion/infrastructure/storage.py','desk_companion/infrastructure/paths.py',
            'scripts/eval_agent.py','desk_companion/evaluation/agent_evals.py','desk_companion/tasks/manager.py',
            'desk_companion/evaluation/agent_eval_judge.py','desk_companion/evaluation/reference_judge.py',
            'desk_companion/tasks/worker.py','desk_companion/collaboration/collaboration_worker.py',
            'desk_companion/collaboration/collaboration_llm.py','desk_companion/automation/workflow_worker.py','desk_companion/automation/workflow_nodes.py',
            'desk_companion/planning/local_calendar.py','desk_companion/collaboration/tebb_tools.py','desk_companion/collaboration/service.py',
            'desk_companion/evaluation/agent_eval_memory.py','desk_companion/evaluation/agent_eval_authoring.py','desk_companion/automation/workflow_tools.py','desk_companion/automation/workflow_capabilities.py','desk_companion/automation/workflow_templates.py','desk_companion/automation/workflows.py','desk_companion/automation/workflow_graph.py','desk_companion/memory/memory_selection.py','desk_companion/memory/memory_inspector.py','desk_companion/memory/context_sources.py','desk_companion/memory/facts.py',
            'desk_companion/evaluation/agent_eval_tools.py','desk_companion/evaluation/agent_eval_lifecycle.py','desk_companion/planning/calendar_proposals.py','scripts/eval_fixture_worker.py',
            'desk_companion/collaboration/research_tools.py','desk_companion/collaboration/readonly_research.py','desk_companion/evaluation/agent_eval_research.py','scripts/eval_readonly_worker.py',
            'desk_companion/evaluation/agent_eval_projects.py','scripts/eval_project_host.py','scripts/eval_project_fixture.py',
            'desk_companion/projects/project_environments.py','desk_companion/projects/project_environment_store.py','desk_companion/infrastructure/resource_lock.py','desk_companion/projects/project_operations.py',
            'desk_companion/projects/project_tools.py','desk_companion/projects/project_receipts.py','desk_companion/projects/project_integrity.py','desk_companion/projects/docker_sandboxes.py',
            'desk_companion/local_api/worker_rpc.py','desk_companion/local_api/bridge.py','desk_companion/local_api/host.py','desk_companion/local_api/server.py',
            'desk_companion/collaboration/execution_context.py','desk_companion/models/model_capacity.py','desk_companion/models/model_tokenizer.py',
            'desk_companion/tasks/task_budgets.py','desk_companion/collaboration/review_limits.py','desk_companion/collaboration/clarification.py','desk_companion/models/model_generation.py',
            'desk_companion/memory/context_pack.py','desk_companion/chat/assistant.py','desk_companion/models/model_catalog.py',
            'desk_companion/infrastructure/json_document.py','desk_companion/collaboration/feedback.py','desk_companion/collaboration/feedback_review.py',
            'desk_companion/collaboration/delivery_feedback.py','desk_companion/integrations/web/web_sources.py','desk_companion/projects/project_workspace.py',
            'desk_companion/integrations/web/web_snapshots.py','desk_companion/knowledge/local_sources.py','desk_companion/projects/workspace_source.py')
    hashes={}
    for name in source_paths:
        raw=(ROOT/name).read_bytes()
        captured=output/'source_snapshot'/name;captured.parent.mkdir(parents=True,exist_ok=True);captured.write_bytes(raw)
        hashes[name]=hashlib.sha256(raw).hexdigest()
    report['source_snapshot']=dict(dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip()),
                                   directory='source_snapshot',capture='before_execution',sha256=hashes)
    from desk_companion.tasks.manager import TaskManager
    from desk_companion.automation.workflows import WorkflowService
    from desk_companion.observability.agent_debug import listing, detail
    command=None if args.live else [sys.executable,'-u',str(ROOT/'scripts/eval_fixture_worker.py')]
    manager=TaskManager(path=profile/'memory/tasks.sqlite3',command=command)
    RESOURCES.callback(manager.shutdown)
    service=WorkflowService(lambda:manager)
    from desk_companion.collaboration.service import initialize_workspace
    from desk_companion.evaluation.agent_eval_tools import prepare, verify
    def save():
        report['summary'],report['totals']=summarize(report['cases'])
        if args.suite=='failures':
            subset=[row for row in report['cases']if row['case_id']in FAILURE_CASES_V1]
            counts,totals=summarize(subset)
            report['comparison_subsets']=dict(failure_v1=dict(planned_cases=list(FAILURE_CASES_V1),summary=counts,totals=totals))
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    try:
        for spec,sample in [(spec,sample) for spec in selected for sample in range(1,args.samples+1)]:
            row=dict(case_id=spec['id'],category=spec['category'],input=spec['prompt'],expected=spec['expected'],expected_state=spec['expected_state'],prerequisite=spec['prerequisite'] or ('configured_model' if args.live else 'local_fixture'),required_tools=spec.get('required_tools',[]),outcome='incomplete',task_id='',call_ids=[],calls=[],tools=[],artifacts=[],usage=None,usage_complete=False,cost=None,elapsed_ms=0)
            row['call_budget']=spec.get('budget',2)
            row['sample']=sample
            report['cases'].append(row);save()
            if spec.get('research_mode')=='atlas_parallel'and os.name!='nt':
                row.update(outcome='skip',reason='windows_parent_exit_protection_required');save();continue
            if spec['prerequisite']:
                row.update(outcome='incomplete',reason='executor_not_implemented:'+spec['prerequisite']);save();continue
            Fixture.spec=spec
            Fixture.release=threading.Event()
            started=time.monotonic()
            row['stage']='prepare'
            try:
                run_id=uuid.uuid4().hex
                if spec.get('executor')=='timeout_probe':
                    from desk_companion.evaluation.agent_eval_timeout import execute
                    def progress(value):row.update(value);save()
                    row.update(execute(spec,model,progress=progress),stage='finished');continue
                if spec.get('executor')=='judge_calibration':
                    from desk_companion.evaluation.agent_eval_judge import execute
                    def progress(value):row.update(value);save()
                    checked=execute(spec,model,timeout=args.timeout,review_effort=args.review_effort,progress=progress,
                        should_cancel=lambda:time.monotonic()-started>=args.timeout or bool(os.environ.get('TEBB_EVAL_CANCEL_FILE')and Path(os.environ['TEBB_EVAL_CANCEL_FILE']).exists()))
                    row.update(checked,task_ids=[checked['task_id']],execution_kind='component_operation',
                        answer=json.dumps(checked.get('assessment',{}),ensure_ascii=False),stage='finished')
                    # The normal finally collector reads the operation's actual
                    # model calls and ledger. No TaskManager state is fabricated.
                    continue
                workspace=profile/'workspaces'/(run_id+'.sqlite3')
                project=spec.get('executor')=='project'
                if not project:initialize_workspace(workspace)
                context=prepare(spec,workspace,run_id,fixture=not args.live)
                row.update(input=context['prompt'],selection=context['selection'],collab_run=run_id)
                lifecycle=spec.get('executor')=='lifecycle'
                verification=None;calls=None
                if project:
                    from desk_companion.evaluation.agent_eval_projects import execute
                    def progress(value):
                        row.update(value)
                        if value.get('root_run'):row['collab_run']=value['root_run']
                        if value.get('project_case',{}).get('stage'):row['stage']=value['project_case']['stage']
                        save()
                    task,verification,task_ids,calls=execute(spec,profile=profile,model_id=model['id'],timeout=args.project_timeout,sample=sample,official=args.live,variant=args.project_variant,progress=progress)
                    row['task_ids']=task_ids;task_id=task_ids[0]if task_ids else''
                    expired=verification.get('deadline_exceeded',False)
                    row['project_case']=verification
                elif spec.get('executor')=='pi_tools':
                    from desk_companion.evaluation.agent_eval_pi_tools import execute
                    def progress(value):row.update(value);save()
                    task,verification,task_ids,calls,expired=execute(spec,profile=profile,model_id=model['id'],timeout=args.timeout,progress=progress)
                    row['task_ids']=task_ids;task_id=task_ids[0]if task_ids else''
                elif spec.get('executor')=='authoring':
                    from desk_companion.evaluation.agent_eval_authoring import execute
                    def progress(value):row.update(value);save()
                    task,verification,task_ids,calls=execute(spec,profile=profile,workspace=workspace,model_id=model['id'],timeout=args.timeout,command=command,progress=progress)
                    row['task_ids']=task_ids;task_id=task_ids[0] if task_ids else ''
                    expired=verification['deadline_exceeded']
                elif spec.get('executor')=='memory':
                    from desk_companion.evaluation.agent_eval_memory import execute
                    def progress(value):row.update(value);save()
                    task,verification,task_ids,calls=execute(spec,profile=profile,workspace=workspace,model_id=model['id'],timeout=args.timeout,command=command,progress=progress)
                    row['task_ids']=task_ids;task_id=task_ids[0] if task_ids else ''
                    expired=verification['deadline_exceeded']
                elif lifecycle:
                    from desk_companion.evaluation.agent_eval_lifecycle import execute
                    def progress(value):row.update(value);save()
                    lifecycle_command=[sys.executable,'-u',str(ROOT/'scripts/eval_readonly_worker.py')]if spec.get('scenario')=='readonly'else command
                    task,verification,task_ids,calls=execute(spec,profile=profile,workspace=workspace,model_id=model['id'],timeout=args.timeout,command=lifecycle_command,progress=progress)
                    row['task_ids']=task_ids;task_id=task_ids[0] if task_ids else ''
                    expired=verification['deadline_exceeded']
                elif spec['category']=='workflow':
                    row['stage']='workflow_save'
                    definition=service.operation('save',dict(name=spec['id']+'-s'+str(sample),graph=dict(nodes=[dict(id='trigger',kind='trigger',config={},position=dict(x=0,y=0)),dict(id='ai',kind='ai',config=dict(prompt=spec['prompt'],model_id=model['id']),position=dict(x=0,y=100))],edges=[dict(source='trigger',target='ai',branch='')])) )
                    if not definition['ok']:
                        row['error']=definition.get('error','workflow definition rejected');raise ValueError('workflow definition rejected')
                    definition=definition['definition']
                    row['stage']='workflow_start'
                    accepted=service.operation('start',dict(id=definition['id'],version=definition['version'],request_id=run_id,mode='full',input={}))
                    if not accepted['ok']:
                        row['error']=accepted.get('error','workflow admission rejected');raise ValueError('workflow admission rejected')
                    run=accepted['run'];task_id=run['task_id'];row['workflow_run']=run['id']
                else:
                    task_id=manager.submit(context['prompt'],'eval-'+run_id,'collaboration',workflow='collaboration',kind=spec.get('kind','chat'),role=dict(id='research',name='验收助手',role='按实际输入完成可验证任务',tools=spec.get('tools',[])),selection=context['selection'],context=context.get('history',[]),members=[],model_id=model['id'],collab_run=run_id,collab_path=str(workspace),budget=spec.get('budget',2),search_budget=spec.get('search_budget',0),fetch_budget=spec.get('fetch_budget',0),task_limits=dict(call_timeout=min(args.timeout,90),task_timeout=args.timeout),sampling=dict(reasoning_effort='low',temperature=0.1,top_p=1),**context.get('request_extra',{}))
                row['task_id']=task_id;save()
                if not lifecycle and not project and spec.get('executor')not in{'memory','authoring','pi_tools'}:row['task_ids']=[task_id]
                row['stage']='wait'
                if not lifecycle and not project and spec.get('executor')not in{'memory','authoring','pi_tools'}:task,expired=wait_task(manager,task_id,started+args.timeout)
                row['deadline_exceeded']=expired
                if spec['category']=='workflow':
                    observed=service.operation('get',dict(run_id=run['id']))['run']
                    row['node_states']={k:v['state'] for k,v in observed['receipts'].items()}
                    task={**task,'answer':observed['receipts'].get('ai',{}).get('output',{}).get('text','')}
                if not lifecycle and not project and spec.get('executor')not in{'memory','authoring','pi_tools'}:verification=verify(spec,task,context)
                row['stage']='verify'
                outcome,evidence=evaluate(spec,task,verification=verification)
                if spec.get('rubric')and task['state']=='succeeded'and not expired:
                    from desk_companion.evaluation.reference_judge import assess
                    judge=assess(spec,task.get('answer',''),judge_model,timeout=min(args.timeout,60),review_effort=args.review_effort,
                        should_cancel=lambda:time.monotonic()-started>=args.timeout or bool(os.environ.get('TEBB_EVAL_CANCEL_FILE')and Path(os.environ['TEBB_EVAL_CANCEL_FILE']).exists()))
                    row.update(judge=judge,goal_checks=judge['goal_checks'],judge_task_ids=[judge['task_id']])
                    states=[c['status']for c in judge['goal_checks']]
                    outcome='false_success'if 'fail'in states else'success'if states and all(s=='pass'for s in states)else'incomplete'
                if expired:outcome='timed_out'
                row.update(outcome=outcome,evidence=evidence,answer=task.get('answer','').replace(model['api_key'],'[redacted]'),termination=task['state'],error=task.get('error','').replace(model['api_key'],'[redacted]'))
                row['task_budget']=task.get('task_budget')or(verification or{}).get('task_budget')
                if verification:
                    row['artifacts']=verification.get('artifacts',[])
                    if spec.get('executor')=='local_calendar':
                        row.update(calendar_before_sha256=verification.get('before_sha256'),calendar_after_sha256=verification.get('after_sha256'))
                if calls is None:calls=listing(task_id=task_id)['items']
                for ident in row.get('judge_task_ids',[]):calls.extend(listing(task_id=ident)['items'])
                row['call_ids']=[v['id'] for v in calls]
                row['calls']=[call_evidence(v) for v in calls]
                usages=[detail(v['id'])['response'].get('usage') for v in calls]
                row['usage'],row['usage_complete']=aggregate_usage(usages)
                row['tools']=[dict(kind=e['kind'],**e['data']) for e in task['events'] if e['kind'] in {'tool_start','tool_end'} and isinstance(e['data'],dict)]
                if row['outcome'] in {'success','needs_input'} and not calls:
                    row.update(outcome='false_success',reason='actual_model_call_not_recorded')
                row['stage']='finished'
            except ProjectPrerequisiteMissing as exc:
                row.update(outcome='skip',reason='official_sdk_prerequisite_missing',error=str(exc))
            except CancellationNotSettled as exc:
                row.update(outcome='timed_out',termination=exc.task['state'],deadline_exceeded=True,cancellation_confirmed=False,error_type=type(exc).__name__)
            except Exception as exc:
                accepted=bool(row.get('task_id')or row.get('task_ids')or row.get('root_run'))
                row.update(outcome='failed'if accepted else'infrastructure_failure',error_type=type(exc).__name__,error=str(exc).replace(model['api_key'],'[redacted]'))
            finally:
                Fixture.release.set()
                complete=refresh_call_evidence(row,listing,detail)
                if not complete and row['outcome'] in {'success','needs_input'}:
                    row.update(outcome='failed',error_type='EvidenceCollectionFailed')
                if row.get('execution_kind')=='component_operation'and row['outcome']=='success'and not row['call_ids']:
                    row.update(outcome='false_success',reason='actual_model_call_not_recorded')
                row['elapsed_ms']=round((time.monotonic()-started)*1000,2);save()
    finally:
        RESOURCES.close()
        # Credentials must not survive the acceptance run.
        (profile/'models.json').unlink(missing_ok=True)
        NETWORK_PATH.unlink(missing_ok=True)
        from desk_companion.evaluation.agent_eval_lifecycle import worker_alive
        for row in report['cases']:
            if not refresh_call_evidence(row,listing,detail) and row['outcome'] in {'success','needs_input'}:
                row.update(outcome='failed',error_type='EvidenceCollectionFailed')
            from desk_companion.tasks.task_budgets import task_view
            ids=row.get('task_ids')or([row['task_id']]if row.get('task_id')else[])
            if ids:row['task_budget']=task_view(ids[0])
        complete=all(row.get('call_evidence_complete',False) for row in report['cases'] if row.get('task_id'))
        observed=[call for row in report['cases'] for call in row.get('calls',[]) if call.get('pid') and call.get('created')]
        # A bounded reviewer runs in this harness process. Its own PID is still
        # alive until this function returns; it is not an orphan task worker.
        alive=[call['id'] for call in observed if call['pid']!=os.getpid()and worker_alive(call)]
        report['cleanup']=dict(model_credential_removed=not CREDENTIAL_PATH.exists(),network_policy_removed=not NETWORK_PATH.exists(),
                               observed_workers_exited=not alive if complete else None,call_evidence_complete=complete,still_alive_call_ids=alive,
                               in_process_call_ids=[call['id']for call in observed if call['pid']==os.getpid()])
        save()
        if previous is None:os.environ.pop('DESK_COMPANION_DATA_DIR',None)
        else:os.environ['DESK_COMPANION_DATA_DIR']=previous
    print(json.dumps(dict(mode=report['mode'],summary=report['summary'],report=str(output/'report.json')),ensure_ascii=False))
    return int(bool(alive) or not complete or any(r['outcome'] in {'failed','false_success','timed_out','incomplete','cancelled','infrastructure_failure'} for r in report['cases']))


if __name__=='__main__':raise SystemExit(run_with_cleanup(main))
