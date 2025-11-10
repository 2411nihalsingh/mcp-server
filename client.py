from fastmcp import Client
import asyncio
import json

# config = {
#     "mcpServers": {
#         "abc": {
#             "command": "python",
#             "args": ["server/analytics_server.py"]
#         }
#     }
# }
#
# client = Client(config)

async def main():
    async with Client("server/analytics_server.py") as client:
        tools = await client.list_tools()
        print(f"Available tools: {[tool.name for tool in tools]}")

        file_path = "data/automotive_inventory_master.xlsx"
        result = await client.call_tool("run_abc_analysis", {
            "excel_uri":file_path,
        })

        json_str = result.content[0].text
        data = json.loads(json_str)
        print("📊 Cost analysis result:")
        print(json.dumps(data, indent=4))

if __name__ == "__main__":
    asyncio.run(main())