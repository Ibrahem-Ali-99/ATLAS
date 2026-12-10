const ACTION_LABELS: Record<string, string> = {
  request_appointment: "Request appointment",
  prepare_customer_response: "Prepare customer response",
  update_lead: "Update lead",
  create_task: "Create task",
  send_email: "Send email",
  book_appointment: "Book appointment",
};

export function formatActionType(actionType: string): string {
  const trimmed = actionType?.trim() || "action";
  return (
    ACTION_LABELS[trimmed] ??
    trimmed.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase())
  );
}