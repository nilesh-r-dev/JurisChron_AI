import { useRef } from "react";
import { Paperclip } from "lucide-react";

export default function FileUpload({ onFiles, disabled = false }) {
  const input = useRef(null);

  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept=".pdf,.docx,.txt,.jpg,.jpeg,.png"
        onChange={event => {
          const files = Array.from(event.target.files);
          event.target.value = "";

          if (files.length) {
            onFiles?.(files);
          }
        }}
      />

      <button
        type="button"
        className="icon-button"
        disabled={disabled}
        title="Upload documents"
        onClick={() => input.current.click()}
      >
        <Paperclip size={21} />
      </button>
    </>
  );
}