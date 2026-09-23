output "project_id" {
  value = oci_devops_project.aep.id
}

output "connection_id" {
  description = "GitHub connection OCID (GITHUB_ACCESS_TOKEN, PAT-based, no manual browser authorization step)."
  value       = oci_devops_connection.github.id
}

output "build_pipeline_ids" {
  description = "Map of service name => OCI DevOps Build Pipeline OCID."
  value = {
    economics           = oci_devops_build_pipeline.economics.id
    action_item_engine  = oci_devops_build_pipeline.action_item_engine.id
    control_plane       = oci_devops_build_pipeline.control_plane.id
    model_hub           = oci_devops_build_pipeline.model_hub.id
    dashboard           = oci_devops_build_pipeline.dashboard.id
    gateway             = oci_devops_build_pipeline.gateway.id
  }
}
