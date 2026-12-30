import json
from pathlib import Path


# ---------------------------------------------------------------------------
# Base tools: always sent to the model.
# ---------------------------------------------------------------------------
def finish_conversation():
    return "done"


def let_user_decide():
    return "done"


# The scratchpad now lives in the database (conversations.scratchpad), so the
# real work is done in Mine.py where the conversation id is known. These stubs
# only exist so the names are registered in tools_map.
def read_scratchpad():
    return "handled by the agent loop"


def update_scratchpad(content: str = ""):
    return "handled by the agent loop"


basetools = [
    {
        "type": "function",
        "function": {
            "name": "finish_conversation",
            "description": "Call this tool when you have finished all tasks.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "let_user_decide",
            "description": "Call this tool when you want the user to decide before proceeding.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_available_tools",
            "description": "Searches the database of available but inactive tools by keyword. Returns the JSON schemas of tools you can request to use.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {
                        "type": "string",
                        "description": "A keyword or comma-separated list of keywords to search for. Searchable keywords: scratchpad, notes, plan."
                    }
                },
                "required": ["keywords"]
            }
        }
    }
]
tools = list(basetools)

# Tools the model has to discover through search_available_tools.
EXTENDED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_scratchpad",
            "description": "Read your long-term planning thoughts, notes, and task progress for this conversation (scratchpad, notes, plan).",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_scratchpad",
            "description": "Overwrite the scratchpad of this conversation with completely updated planning notes or task checkmarks (scratchpad, notes, plan).",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "The entire new text content of the scratchpad."
                    }
                },
                "required": ["content"]
            }
        }
    }
]

# Optional extra schema files (JSON lists of tool schemas) that are searchable.
ACTIVE_JSON_SCHEMAS: list[Path] = []


def _matches(tool: dict, search_terms: list[str]) -> bool:
    func_data = tool.get("function", {})
    haystack = " ".join([
        func_data.get("name", "").lower(),
        func_data.get("description", "").lower(),
        json.dumps(func_data.get("parameters", {})).lower(),
    ])
    return any(term in haystack for term in search_terms)


def search_available_tools(keywords: str) -> str:
    """
    Searches the extended tools (and any active JSON schema files) for the
    keywords and returns the exact JSON schema of every match.
    """
    search_terms = [k.strip().lower() for k in keywords.split(",") if k.strip()]
    if not search_terms:
        return "Give at least one keyword."

    matched_schemas = [t for t in EXTENDED_TOOLS if _matches(t, search_terms)]

    for json_path in ACTIVE_JSON_SCHEMAS:
        if not json_path.exists():
            continue
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                schemas = json.load(f)
            if not isinstance(schemas, list):
                continue
            for tool in schemas:
                if _matches(tool, search_terms) and tool not in matched_schemas:
                    matched_schemas.append(tool)
        except Exception as e:
            return f"Error reading schema file {json_path.name}: {str(e)}"

    if not matched_schemas:
        return f"No tools found matching the keywords: '{keywords}'"
    return json.dumps(matched_schemas, indent=2)


tools_map = {
    "finish_conversation": finish_conversation,
    "let_user_decide": let_user_decide,
    "read_scratchpad": read_scratchpad,
    "update_scratchpad": update_scratchpad,
    "search_available_tools": search_available_tools,
}
