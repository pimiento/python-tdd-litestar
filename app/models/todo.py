from msgspec import Struct, field


class TodoItem(Struct):
    text: str = field(name="item_text")
