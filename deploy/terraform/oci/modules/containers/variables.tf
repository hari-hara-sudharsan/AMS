variable "name_prefix" { type = string }
variable "compartment_ocid" { type = string }
variable "availability_domain" { type = string }
variable "subnet_id" { type = string }
variable "nsg_id" { type = string }

variable "ocir_repository_url" { type = string }
variable "ocir_pull_secret" {
  type      = string
  sensitive = true
  default   = ""
}

variable "gateway_image" { type = string }
variable "model_hub_image" { type = string }
variable "dashboard_image" { type = string }
variable "opa_image" { type = string }
variable "economics_image" { type = string }
variable "action_item_engine_image" { type = string }
variable "control_plane_image" { type = string }

# Accepted for interface parity — see root variables.tf's note. NOT used to
# size anything: OCI Container Instances have no min/max autoscaling, exactly
# one instance per app is always created regardless of this value.
variable "scale" {
  type = map(object({
    min = number
    max = number
  }))
}

variable "gateway_target_port" {
  type    = number
  default = 4000
}
variable "model_hub_target_port" {
  type    = number
  default = 8080
}
variable "dashboard_target_port" {
  type    = number
  default = 3000
}
variable "opa_target_port" {
  type    = number
  default = 8181
}
variable "economics_target_port" {
  type    = number
  default = 8001
}
variable "action_item_engine_target_port" {
  type    = number
  default = 8002
}
variable "control_plane_target_port" {
  type    = number
  default = 8003
}

variable "gateway_env" {
  type    = map(string)
  default = {}
}
variable "gateway_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "model_hub_env" {
  type    = map(string)
  default = {}
}
variable "dashboard_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "economics_env" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "action_item_engine_env" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "control_plane_env" {
  type      = map(string)
  sensitive = true
  default   = {}
}

variable "tags" { type = map(string) }
