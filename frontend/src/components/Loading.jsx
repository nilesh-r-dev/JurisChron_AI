export default function Loading({
  message = "Generating your answer..."
}) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="spinner" />
      {message}
    </div>
  );
}