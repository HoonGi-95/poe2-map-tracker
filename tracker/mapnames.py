"""게임 로그에서 맵의 이름을 읽는다(사용자 결정 2026-12-22: 지역 ID 대신 한글 이름으로).

지역에 들어가면 로그에 이렇게 찍힌다(docs/run-tracking.md "맵 이름 줄"):

    Generating level 79 area "MapSample" with seed 1
    [SCENE] Set Source [(null)]
    [SCENE] Set Source [예시 맵]

아틀라스를 열었다 닫거나 맵 안의 다른 구역에 들어가도 Set Source가 또 찍히고 "아틀라스", "(unknown)" 같은 값도 나온다.
그래서 지역 줄 뒤에 처음 나온 이름이고, 바로 앞 Set Source가 "(null)"일 때만 그 지역의 이름으로 본다. "(null)"은 지역 줄보다
먼저 찍히기도 한다. 그 밖에는 모름으로 둔다.
"""
NULL = "(null)"


class NameReader:
    def __init__(self):
        self.area = None        # 이름을 기다리는 지역 ID
        self.after_null = False     # 바로 앞 Set Source가 (null)이었는지

    def enter(self, area):
        """지역 줄을 읽었다. area: 이름을 알고 싶은 지역 ID. 경로석 맵이 아니면 None."""
        self.area = area

    def scene(self, name):
        """Set Source 줄을 읽었다. 지금 지역의 이름이 확실하면 (지역 ID, 이름), 아니면 None."""
        after_null, self.after_null = self.after_null, name == NULL
        if self.after_null:
            return None
        area, self.area = self.area, None       # 처음 나온 것만 본다
        name = name.strip()
        if area is None or not after_null or not name or (name[0] == "(" and name[-1] == ")"):
            return None
        return area, name
