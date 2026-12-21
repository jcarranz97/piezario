{{- define "piezario.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end }}

{{- define "piezario.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "piezario.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/* registry/repository:tag, the tag required so nothing deploys "latest". */}}
{{- define "piezario.image" -}}
{{- $tag := required "image.tag is required (use the git sha)" .root.Values.image.tag -}}
{{- printf "%s/%s:%s" .root.Values.image.registry .repository $tag -}}
{{- end }}

{{- define "piezario.postgresHost" -}}
{{ include "piezario.fullname" . }}-postgres
{{- end }}

{{/*
DATABASE_URL assembled inside the pod from POSTGRES_PASSWORD, so the
password lives only in the Secret. Must follow a POSTGRES_PASSWORD entry.
*/}}
{{- define "piezario.databaseEnv" -}}
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: postgres-password
- name: DATABASE_URL
  value: {{ printf "postgresql+psycopg://%s:$(POSTGRES_PASSWORD)@%s:%v/%s" .Values.postgresql.username (include "piezario.postgresHost" .) .Values.postgresql.port .Values.postgresql.database | quote }}
{{- end }}

{{/*
Environment shared by the API and the worker. Includes databaseEnv.
*/}}
{{- define "piezario.appEnv" -}}
{{ include "piezario.databaseEnv" . }}
- name: DEBUG
  value: {{ .Values.backend.debug | quote }}
- name: SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: secret-key
- name: SOURCE_TOKEN_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: source-token-key
- name: MEDIA_ROOT
  value: /data/files
{{- end }}

{{/* The file store, mounted by the API and the worker. */}}
{{- define "piezario.filesVolume" -}}
- name: files
  persistentVolumeClaim:
    claimName: {{ include "piezario.fullname" . }}-files
{{- end }}

{{- define "piezario.podSecurity" -}}
runAsNonRoot: true
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end }}

{{- define "piezario.containerSecurity" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end }}

{{/*
The API's browser-facing address, for download links (FR-168).
*/}}
{{- define "piezario.publicApiUrl" -}}
{{- if .Values.backend.publicUrl -}}
{{- .Values.backend.publicUrl -}}
{{- else if and .Values.ingress.enabled .Values.ingress.hosts.backend -}}
{{- printf "http://%s/api/v1" .Values.ingress.hosts.backend -}}
{{- end -}}
{{- end }}
