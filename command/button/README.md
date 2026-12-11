## Button Command (`/button`)

- Format rich messages (Telegram entities, Rich Markdown, or existing rich messages) with inline buttons using the Telegram Bot API `sendRichMessage` endpoint.

## Example Usage

- Reply to a message with `/button` (or `/button [Text](buttonurl://[URL])` to attach buttons to any replied message)
- Message after `/button` command
  ```txt
  /button This is a **rich** message with button

  [GitHub](buttonurl://[URL])
  ```

## Formatting

- Normal button format:
  ```txt
  [Text](buttonurl://[URL])
  ```

- Primary button format:
  ```txt
  [Text](buttonurl#primary://[URL])
  ```

- Success button format:
  ```txt
  [Text](buttonurl#success://[URL])
  ```

- Danger button format:
  ```txt
  [Text](buttonurl#danger://[URL])
  ```

- Same line with last button:
  ```txt
  [Button 1](buttonurl://[URL])
  [Button 2](buttonurl://[URL]:same)
  ```
