export function isClientHandoffDelivered(trainer) {
  return trainer?.client_slots_sent === true &&
    Boolean(String(trainer?.client_slots_email_id || '').trim()) &&
    ['sent_to_client', 'confirmed_by_client', 'selected_by_client', 'interview_link_sent', 'client_interview_send_failed'].includes(String(trainer?.slot_status || '').toLowerCase())
}

export function pipelineStepComplete(step, currentStep, trainer) {
  return step === 3 ? isClientHandoffDelivered(trainer) : step < currentStep
}

export function enforceHandoffBeforeInterview(stage, trainer) {
  const normalizedStage = String(stage || '').trim().toLowerCase()
  if (['interview_scheduled', 'interview_completed'].includes(normalizedStage) && !isClientHandoffDelivered(trainer)) {
    return 'slot_booked'
  }
  return normalizedStage
}
