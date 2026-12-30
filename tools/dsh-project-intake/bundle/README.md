# Self Controlled project intake — DSH bundle

This is a configuration-only DeepSeek Harness bundle. It registers the `@deepseek-ai/dsh-mcp-client` plugin for the remote Streamable HTTP MCP server at `http://self.liushihao.top/api/v1/project-intake/mcp`, with the namespace `sc_project`.

It does not contain executable plugin code, approve documents, or embed a token. The client resolves `${credential:SC_PROJECT_TOKEN}` from the DSH credential store and sends it only to that endpoint.

See the parent directory README for binding, credential setup, workspace instructions, and verification.
