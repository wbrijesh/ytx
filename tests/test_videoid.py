import pytest

from ytx.errors import USAGE, YtxError
from ytx.videoid import parse_video_id

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("text", [
    ID,
    f"  {ID}\n",
    f"https://www.youtube.com/watch?v={ID}",
    f"https://www.youtube.com/watch?v={ID}&t=42s&list=PL123",
    f"https://www.youtube.com/watch?feature=share&v={ID}",
    f"youtube.com/watch?v={ID}",
    f"https://m.youtube.com/watch?v={ID}",
    f"https://music.youtube.com/watch?v={ID}",
    f"https://youtu.be/{ID}",
    f"https://youtu.be/{ID}?si=abc",
    f"youtu.be/{ID}",
    f"https://www.youtube.com/shorts/{ID}",
    f"https://www.youtube.com/embed/{ID}",
    f"https://www.youtube.com/live/{ID}?feature=share",
    f"https://www.youtube-nocookie.com/embed/{ID}",
])
def test_accepts(text):
    assert parse_video_id(text) == ID


@pytest.mark.parametrize("text", [
    "",
    "hello",
    "dQw4w9WgXc",  # 10 chars
    f"https://example.com/watch?v={ID}",
    "https://www.youtube.com/watch",
    "https://www.youtube.com/@somechannel",
    "https://www.youtube.com/playlist?list=PL123",
    "https://youtu.be/",
])
def test_rejects(text):
    with pytest.raises(YtxError) as e:
        parse_video_id(text)
    assert e.value.code == USAGE
