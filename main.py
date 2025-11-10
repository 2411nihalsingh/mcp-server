import asyncio

from dotenv import load_dotenv
from langchain_groq import ChatGroq
import os
from mcp_use import MCPAgent, MCPClient

async def run_memory_chat():
    """Run a chat using MCPAgent's built-in conversation memory."""
    load_dotenv()
    config_file = "config_mcp.json"

    print("Initializing chat...")

    client = MCPClient.from_config_file(config_file)
    llm = ChatGroq(model="qwen/qwen3-32b",api_key=os.getenv("GROQ_API_KEY"))

    agent = MCPAgent(
        llm=llm,
        client=client,
        max_steps=5,
        system_prompt= (
    "You are a helpful assistant with access to tools from an inventory and supplier management system,that ONLY returns the raw output from tools, no explanations."
    "For general conversation, respond naturally. "
    "If a user asks for analysis, diagnostics, or reports, identify and use the most relevant tool available. "
    "Tools are named using the format '<server>_<tool_name>' (e.g., 'inventory_analysis_run_abc_analysis'). "
    "Only call a tool if you are confident it matches the user's intent. "
    "If required arguments are missing, ask the user for them first instead of calling the tool immediately. "
    "Return the **original tool output exactly as received** without summarizing, rewriting, or manipulating the data in any way. "
),
        memory_enabled=False,
        auto_initialize=True,
        # use_server_manager=True,
        raw_output_mode= True
    )

    # mcp_use.set_debug(2)
    print("\n===== Interactive MCP Chat =====")
    print("Type 'exit' or 'quit' to end the conversation")
    print("Type 'clear' to clear conversation history")
    print("==================================\n")

    try:

        while True:
            user_input = input("\nYou: ")

            if user_input.lower() in ["exit", "quit"]:
                print("Ending conversation...")
                break

            if user_input.lower() == "clear":
                agent.clear_conversation_history()
                print("Conversation history cleared.")
                continue

            print("\nAssistant: ", end="", flush=True)

            try:
                response = await agent.run(user_input)
                with open("chat_responses.txt", "a", encoding="utf-8") as f:
                    f.write(response)

                print(response)

            except Exception as e:
                print(f"\nError: {e}")

    finally:
        # Clean up
        if client and client.sessions:
            await client.close_all_sessions()


if __name__ == "__main__":
    asyncio.run(run_memory_chat())
