"""Structured tool contract for the normal tebb task executor."""
from desk_companion.planning.agent_cards import KINDS


def object_schema(properties, required=None):
    return dict(type='object', properties=properties,
                required=list(properties) if required is None else required, additionalProperties=False)


def array(items):
    return dict(type='array', items=items)


def specs(request, product):
    string = dict(type='string')
    question = object_schema(dict(id=string, prompt=string, choices=array(string), answer=dict(type='integer',description='正确选项的零起始下标'), hint=string, mastery=string))
    source = object_schema(dict(id=string, title=string, url=string))
    node = object_schema(dict(id=string, title=string, sources=array(source), question=question, review=question))
    definition = object_schema(dict(title=string, nodes=array(node)))
    item = object_schema(dict(id=string, label=string, detail=string,
        basis=dict(type='string',pattern='^(user|S[0-9A-F]{12})$',
                   description='用户给出的信息用 user（默认，可省略）。引用已读网页时填写真实来源编号。'),
        step_number=dict(type='integer',description='仅 checklist 可选：当前运行清单的真实步骤编号，从1开始；状态由系统投影')),
        ['id','label','detail'])
    fields = dict(kind=dict(type='string',enum=list(KINDS)), title=string,summary=string,items=array(item),
                  definition=definition,card_id=string,revision=dict(type='integer'))
    out = []
    for name, description, schema in (
        ('agent_cards_list','查询本会话在今日已经保留的卡、编号及 revision，修订已有内容前先查。',object_schema({})),
        ('agent_card_save','将有依据、值得用户继续使用的任务结果保存到今日。学习路线含可作答与复习题，须提交 definition；comparison 比较有依据的选项；checklist 展示可跟进的行动。不补造开销、进度、送达或完成状态。更新需用已有 card_id 和 revision。回执 ok 后才能声称已保存。',object_schema(fields,['kind','title','summary','items']))):
        out.append(dict(type='function', function=dict(name=name,description=description,parameters=schema),
                        read_only=name=='agent_cards_list',implementation=lambda args,n=name:product(n,{**args,'_task_id':request['task_id']})))
    return out
