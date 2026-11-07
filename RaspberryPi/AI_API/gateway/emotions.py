"""Jarvis's feeling, read from the Vietnamese words it says, for the face on the device."""
import re
import unicodedata

KEYWORDS = {
    "sad": ["xin lỗi", "rất tiếc", "không tìm thấy", "đáng tiếc"],
    "happy": ["chúc mừng", "tốt lành", "rất vui", "cảm ơn", "cám ơn", "đã xong"],
    # "tuyệt đối" (absolutely) and "yêu cầu" (request) are everyday words with no such feeling.
    "excited": ["tuyệt vời", "tuyệt(?! đối)", "wow", "quá đỉnh"],
    "surprised": ["thật sao", "ồ", "bất ngờ"],
    "love": ["yêu(?! cầu)", "thích quá", "dễ thương"],
    "confused": ["không hiểu", "chưa rõ", "nghe không rõ"],
    "sleepy": ["ngủ ngon", "buồn ngủ"],
    "playful": ["hì hì", "hihi", "haha", "ha ha", "đùa", "trêu", "bí mật", "lém"],
    "pout": ["dỗi", "hừ", "hờn", "không thèm"],
    "curious": ["tò mò", "thú vị"],
    "caring": ["mình hiểu", "tôi hiểu", "đừng buồn", "thương quá"],
    "crying": ["khóc", "hu hu", "huhu"],
    "angry": ["tức quá", "bực quá"],
    "shy": ["ngại quá", "xấu hổ", "mắc cỡ"],
    "proud": ["tự hào"],
    "bored": ["chán quá"],
    "scared": ["sợ quá", "đáng sợ"],
    "dizzy": ["chóng mặt", "hoa mắt"],
    "laughing": ["buồn cười", "cười chết"],
}
_ALTERNATIVES = "|".join(f"(?P<{name}>{'|'.join(words)})" for name, words in KEYWORDS.items())
PATTERN = re.compile(unicodedata.normalize("NFC", rf"(?<!\w)(?:{_ALTERNATIVES})(?!\w)"))


def emotion_of(text):
    """The latest match wins, since the feeling follows the most recent words."""
    # NFC, because a decomposed "ồ" would end the word at its combining marks and match inside "hồ".
    text = " ".join(unicodedata.normalize("NFC", text).lower().split())
    emotion = None
    for match in PATTERN.finditer(text):
        emotion = match.lastgroup
    return emotion
