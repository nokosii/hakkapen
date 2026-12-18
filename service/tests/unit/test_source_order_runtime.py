"""Exercise the actual AgentScope reply/reasoning/acting chain with fixture I/O."""
import uuid
from types import SimpleNamespace
import pytest
from agentscope.agent import Agent, ModelConfig, ReActConfig
from agentscope.message import TextBlock, ToolCallBlock, UserMsg
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, Toolkit
from hakka_service.rag_first import RagFirstMiddleware, RETRIEVAL_TOOL
from hakka_service.prompts import SYSTEM_PROMPT

EXAMPLES = [
 '請教我三句日常生活常用的客語問候，並說明使用情境。',
 '請幫我把「我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了」翻成客語。',
 '不同腔調的客語中湯圓怎麼說',
 '請介紹客庄「擐雞酒」的習俗',
]

class ScriptedCalls(MiddlewareBase):
 def __init__(self, sequence):
  self.sequence=iter(sequence);self.choices=[]
 async def on_model_call(self,agent,input_kwargs,next_handler):
  self.choices.append(input_kwargs['tool_choice'])
  name=next(self.sequence,None)
  content=[ToolCallBlock(id=str(uuid.uuid4()),name=name,input='{}')] if name else [TextBlock(text='已依資料回答。')]
  return ChatResponse(content=content,is_last=True)

async def runtime(sequence):
 executed=[]
 def tool(name):
  async def invoke() -> str:
   executed.append(name)
   return '本來源資料不足（測試資料）'
  invoke.__name__=name
  return FunctionTool(invoke,is_read_only=True,permission=PermissionDecision(behavior=PermissionBehavior.ALLOW,message='fixture'))
 async def tokens(*args, **kwargs):return 0
 model=SimpleNamespace(model='fixture',context_size=32768,count_tokens=tokens,formatter=SimpleNamespace(supported_input_media_types=[]))
 script=ScriptedCalls(sequence)
 agent=Agent(name='hakkaGPT',system_prompt=SYSTEM_PROMPT,model=model,
  toolkit=Toolkit(tools=[tool(n) for n in [RETRIEVAL_TOOL,'hakka_translate','search_web']]),
  middlewares=[RagFirstMiddleware(),script],model_config=ModelConfig(max_retries=0),react_config=ReActConfig(max_iters=8))
 return agent,script,executed

@pytest.mark.parametrize('question',EXAMPLES)
async def test_new_examples_obey_order_in_native_runtime(question):
 agent,script,executed=await runtime([RETRIEVAL_TOOL,'hakka_translate','search_web'])
 answer=await agent.reply(UserMsg('user',question))
 assert executed == [RETRIEVAL_TOOL,'hakka_translate','search_web']
 assert script.choices[0].mode == RETRIEVAL_TOOL
 assert 'search_web' not in script.choices[1].tools
 assert 'search_web' in script.choices[2].tools
 assert answer.get_text_content() == '已依資料回答。'

async def test_native_runtime_denies_model_that_tries_web_first():
 agent,script,executed=await runtime(['search_web',RETRIEVAL_TOOL,'hakka_translate','search_web'])
 await agent.reply(UserMsg('user',EXAMPLES[-1]))
 assert executed == [RETRIEVAL_TOOL,'hakka_translate','search_web']
 assert script.choices[1].mode == RETRIEVAL_TOOL
