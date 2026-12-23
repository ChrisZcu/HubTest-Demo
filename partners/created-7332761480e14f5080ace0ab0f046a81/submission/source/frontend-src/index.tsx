/** @jsxRuntime automatic */
const React=window.React;
const {Paper,Title,Text,TextInput,Button}=require('@alayadb-ai/partner-ui');
function Panel({partner,moduleId,isPreview=false}) {
  const [text,setText]=React.useState('');
  const [saved,setSaved]=React.useState('');
  const [error,setError]=React.useState('');
  async function request(input) {
    const response=await window.AlayaBoxPartnerRuntime.partnerFetch(moduleId,'/tools/cards',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({input,idempotencyKey:'ui:'+Date.now(),agentBinding:{agentId:moduleId+':assistant',bindings:{}}})
    });
    if(!response.ok) throw new Error('业务请求失败 '+response.status);
    const value=await response.json();setSaved(value.data.text);
  }
  React.useEffect(()=>{if(!isPreview)request({text:''}).catch(e=>setError(String(e)))},[moduleId,isPreview]);
  return <Paper p="xl"><Title>我的知识卡片 2</Title><Text>记录今天最有趣的发现</Text>
    <TextInput label="卡片内容" value={text} onChange={e=>setText(e.currentTarget.value)}/>
    <Button disabled={isPreview} onClick={()=>request({text}).catch(e=>setError(String(e)))}>保存卡片</Button>
    <Text>{saved}</Text><Text>{error}</Text>
    <Button disabled={!partner} onClick={()=>partner.openDock(moduleId,{agentBinding:{agentId:moduleId+':assistant'}})}>开始对话</Button>
  </Paper>
};window.AlayaBoxPartner={Panel};