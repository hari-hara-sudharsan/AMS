output "github_connection_installation_uri" {
  description = "Console URL to complete the one-time GitHub App install/authorize handshake for the Cloud Build connection (see main.tf's header comment). Non-null only once GCP has assigned it — re-check the console / re-run `terraform apply` if this is null right after the first apply."
  value       = try(google_cloudbuildv2_connection.github.installation_state[0].action_uri, null)
}

output "connection_name" {
  value = google_cloudbuildv2_connection.github.name
}

output "repository_name" {
  value = google_cloudbuildv2_repository.repo.name
}

output "trigger_ids" {
  description = "Map of service key => Cloud Build trigger ID."
  value       = { for k, t in google_cloudbuild_trigger.svc : k => t.trigger_id }
}
