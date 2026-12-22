# AlayaHub 伙伴仓库

这里公开存放 AlayaBox 伙伴市场里所有已上架伙伴的源码。

- `partners/<伙伴编号>/submission/`：作者提交的内容，原样保存。
- `partners/<伙伴编号>/requirements.lock`、`build.json`：平台生成的依赖锁和构建结果。
- `tools/`：检查与构建程序。任何人都可以用它从源码重建伙伴包，核对市场里下载到的就是这份源码。
- 每个版本有一个标签 `<伙伴编号>@<版本>`，安装包在同名的发布附件里。

自己核对一个版本（需要 Python 3.11 以上，macOS 或 Linux）：

```bash
git checkout <伙伴编号>@<版本>
python3 tools/build_partner.py rebuild partners/<伙伴编号> --output /tmp/check
```

## 上架

先在 AlayaBox 的 AgentLegoX 里把伙伴发布到本机，再到「智能伙伴 › 我的上架」点「上架」即可，不需要 GitHub 账号。本仓库由平台自动写入，不直接接受合并请求。

## 许可

每个伙伴的版权归其作者所有，许可以作者在 `submission.json` 中填写的为准。没有填写的，表示作者未声明许可。

发现侵权或安全问题，请提交 issue。
