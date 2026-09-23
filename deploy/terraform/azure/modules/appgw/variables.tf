variable "name_prefix" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "subnet_id" { type = string }
variable "dns_label" { type = string }
variable "backend_fqdn" {
  description = "Dashboard Container App's public HTTPS FQDN (no scheme) — the App Gateway backend pool routes to this by hostname, not by IP, since there is no VM anymore. See modules/container_apps output `dashboard_hostname`."
  type        = string
}
variable "tags" { type = map(string) }
