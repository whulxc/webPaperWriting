# 会话侧栏 PDF 预览夹具

此测试用真实 Chromium 和本地 `postMessage` 宿主加载完整 MCP Apps 资源。它不是 ChatGPT 客户端，也不证明实际 App 已注册会话侧栏入口。

输入需要同一不可变版本的完整分片记录目录、`paper_pdf_preview` 返回的 `structuredContent` 另存为 `selection.json`，以及其 `resources/read` 返回的完整 HTML。分片可采用正常 MCP `structuredContent` 或独立接收器的 `source_tool/request/result` 记录；不读取原始本地 PDF，不再次请求网络分片。

```bash
NODE_PATH=/absolute/node_modules node tests/run_pdf_preview_browser.cjs \
  --fixture /absolute/captured-chunk-records \
  --selection /absolute/selection.json \
  --view /absolute/view.html \
  --output /absolute/new-browser-evidence \
  --executable /absolute/chromium
```

验收支持旧双语归档和 `completed_build` 单语、双语选择。后者将真实工具回执通过 `ui/notifications/tool-result` 发给组件，组件以该回执内的 `preview_request` 再次核验当前项目、绑定版本和 PDF 哈希，并自动打开首份 PDF。夹具逐份渲染第 1 页及第 3 页（短文档使用末页），保存页面图、整个侧栏截图及机器报告。它检查整文件 SHA、页码、非空像素和中文首页标题区域，必须另做视觉检查；只检查“Canvas 非空”不能发现中文字全空的问题。随后模拟绑定身份变化，要求清空并禁用旧页；缺少 `serverTools` 时显示宿主能力缺口；坏片不能显示 PDF。全过程不发起下载或访问外部 PDF、脚本及字体 URL。

旧归档入口沿用当前绑定配置中的 `pdf_preview.version/build_ids` 及空参数调用。新构建需启用 `pdf_preview.allow_completed_builds=true`，并显式传当前 `project_id`、`expected_config_revision`、安全版本标签 `version`、一份或两份 `build_ids` 及同语言的 `expected_sha256`。服务核实本项目的成功 TeX 构建、冻结输入、可信语言和主 PDF；请求中无法指定文件路径。选择保存在各次工具回执内，其他会话的新构建不会替换已经打开的预览。打开语言和翻页时重新验证项目、Native、配置及所选稿件身份，分片另带项目和配置 SHA。

注册采用 `openai/ui.entrypoints=[{type:"thread"}]`，未注册 `.pdf` 文件处理器。实际客户端是否显示入口、是否支持组件工具桥接，须在第四测试 App 维护部署、工具刷新后另行验收。该 Canvas 预览器也不冒称宿主的默认原生 PDF 查看器。

