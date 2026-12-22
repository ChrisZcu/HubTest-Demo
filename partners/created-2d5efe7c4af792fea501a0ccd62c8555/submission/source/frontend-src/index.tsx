const React = window.React;
const { Paper, Title, Text, Stack, Button } = require("@alayadb-ai/partner-ui");
function Panel({ partner, moduleId }) {
  return <Paper p="xl"><Stack><Title order={2}>{"市场测试伙伴"}</Title>
    <Text>{"用于验证 AlayaHub 上架与安装流程的测试伙伴。"}</Text><Button disabled={!partner} onClick={() => partner.openDock(moduleId, {agentBinding:{agentId:moduleId+':assistant'}})}>开始对话</Button>
  </Stack></Paper>;
}
window.AlayaBoxPartner = { Panel };
