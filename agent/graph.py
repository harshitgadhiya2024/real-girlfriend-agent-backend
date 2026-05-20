from langgraph.graph import END, StateGraph

from agent.nodes import (
    generate_response_node,
    handle_error_node,
    load_memory_node,
    save_history_node,
    synthesize_speech_node,
    transcribe_audio_node,
)
from agent.state import AgentState


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("transcribe", transcribe_audio_node)
    graph.add_node("load_memory", load_memory_node)
    graph.add_node("generate", generate_response_node)
    graph.add_node("save_history", save_history_node)
    graph.add_node("synthesize", synthesize_speech_node)
    graph.add_node("handle_error", handle_error_node)

    graph.set_entry_point("transcribe")
    graph.add_edge("transcribe", "load_memory")
    graph.add_edge("load_memory", "generate")
    graph.add_edge("generate", "save_history")

    graph.add_conditional_edges(
        "save_history",
        lambda state: "handle_error" if state.get("error") else "synthesize",
        {"synthesize": "synthesize", "handle_error": "handle_error"},
    )

    graph.add_edge("synthesize", END)
    graph.add_edge("handle_error", END)
    return graph.compile()


girlfriend_graph = build_graph()
