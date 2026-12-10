# SNS 직접 발행 시험

기존 jisu-video 작업에서 검수한 영상과 이미지를 그대로 쓴다. 이 작업은 실행할 채널을 한 곳씩 선택하며, 기본 모드는 계정 확인이다. Metricool과 별개로 동작한다. 매일 공개 일정은 채널별 공개 확인 및 이전 발행 작업과의 전환을 마친 뒤 별도로 연결한다.

| 대상 | GitHub Actions 변수 | GitHub Actions 비밀 값 |
| --- | --- | --- |
| Threads | THREADS_USERNAME | THREADS_ACCESS_TOKEN |
| Instagram | INSTAGRAM_USERNAME | INSTAGRAM_ACCESS_TOKEN |
| Facebook | FACEBOOK_PAGE_ID | FACEBOOK_PAGE_TOKEN |
| YouTube JD행정사 | 코드에 고정한 기존 채널 ID | YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN |

- Threads 앱은 본인 계정의 게시 권한으로 인증한다. 첫 답글까지 읽어 확인하려면 관련 권한도 부여한다. 만료 전에 장기 토큰을 갱신한다.
- Instagram은 Instagram Login으로 발급한 프로 계정 토큰과 게시 권한을 쓴다. Facebook Login 토큰과 교체해서 쓰지 않는다.
- Facebook은 해당 페이지의 페이지 토큰과 게시 및 댓글 작성 권한을 쓴다.
- YouTube는 업로드와 채널·영상 조회가 가능한 Google OAuth 권한을 쓴다. 외부 OAuth 앱을 테스트 상태로 유지하면 갱신 토큰이 만료될 수 있다.
- 실제 키와 토큰은 GitHub Actions Secrets에 넣는다. 코드, 원고 파일, GitHub 실행 출력에 남기지 않는다.

Actions의 **JD direct social verification**에서 먼저 채널을 선택해 기본 모드로 실행한다. 연결 확인 성공은 발행 성공으로 기록하지 않는다. 공개 발행 테스트는 검수한 파일을 manifest로 지정하고 **Publish this exact reviewed post immediately**를 선택한다. 같은 채널과 파일 경로의 앞선 실발행 실행이 있으면 두 번째 실행을 차단한다. 실패하거나 출력이 끊겼다면 플랫폼에서 게시 여부를 확인한 다음, 기존 글을 중복 발행하지 않도록 수동으로 복구한다. 발행 자체가 확인됐으나 댓글·답글 확인에 실패했다면 본문을 다시 게시하지 않는다.

Manifest는 social/posts/ 아래에 주제별·일자별로 고정한다. 공개 저장소에는 공개 가능한 원고와 공개 가능한 미디어 주소만 넣는다. media_url은 Meta가 내려받을 수 있는 HTTPS 주소다. 영상은 MP4, 이미지는 Instagram에서 읽을 수 있는 JPEG로 준비한다. detail_url은 글에 해당하는 실제 상세페이지를 쓴다.

```json
{
  "kind": "video",
  "media_url": "https://example.com/media/date-title.mp4",
  "detail_url": "https://example.com/guides/topic/",
  "captions": {
    "threads": "Threads용 원고",
    "instagram": "Instagram용 원고",
    "facebook": "Facebook용 원고",
    "youtube": "YouTube용 영상 소개"
  },
  "youtube_title": "검수한 쇼츠 제목",
  "made_for_kids": false
}
```

Threads 첫 답글과 Facebook 댓글은 상세페이지 링크를 등록한 뒤 조회한다. Instagram 첫 댓글은 실제 지원을 검증하기 전까지 결과에 완료로 표시하지 않는다. YouTube Shorts의 설명·댓글 외부 링크는 클릭할 수 없으므로 영상에서 채널 프로필 링크를 안내한다. 각 실행의 영수증에는 확인한 공개 URL이나 실패 이유가 남는다. 이전 예약과의 전환, 미디어 호스팅, 토큰 유지 및 매일 실행은 운영을 켜기 전 검증할 항목이다.
