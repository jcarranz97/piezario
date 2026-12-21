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
# Optional: without it the online icon search uses svgapi.com's shared,
# throttled demo key.
- name: SVGAPI_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: svgapi-key
      optional: true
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

{{/*
The backup and restore pods: two phases of files/backup.sh, the first as
an init container, each in the image that has its tool — pg_dump and
pg_restore in postgres, rclone in rclone. Args: root, phases (two
names), filesReadOnly.
*/}}
{{- define "piezario.backupPod" -}}
{{- $root := .root -}}
{{- $pg := printf "%s:%s" $root.Values.postgresql.image.repository $root.Values.postgresql.image.tag -}}
{{- $first := index .phases 0 -}}
{{- $second := index .phases 1 -}}
{{- with $root.Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  seccompProfile:
    type: RuntimeDefault
initContainers:
  - name: {{ $first }}
    image: {{ if eq $first "dump" }}{{ $pg }}{{ else }}{{ $root.Values.backup.rclone.image }}{{ end }}
    command: ["sh", "/scripts/backup.sh", {{ $first | quote }}]
    env:
      {{- include "piezario.backupEnv" $root | nindent 6 }}
    volumeMounts:
      {{- include "piezario.backupMounts" (dict "root" $root "filesReadOnly" .filesReadOnly) | nindent 6 }}
    resources:
      {{- toYaml $root.Values.backup.resources | nindent 6 }}
    securityContext:
      {{- include "piezario.containerSecurity" $root | nindent 6 }}
containers:
  - name: {{ $second }}
    image: {{ if eq $second "restore" }}{{ $pg }}{{ else }}{{ $root.Values.backup.rclone.image }}{{ end }}
    command: ["sh", "/scripts/backup.sh", {{ $second | quote }}]
    env:
      {{- include "piezario.backupEnv" $root | nindent 6 }}
    volumeMounts:
      {{- include "piezario.backupMounts" (dict "root" $root "filesReadOnly" .filesReadOnly) | nindent 6 }}
    resources:
      {{- toYaml $root.Values.backup.resources | nindent 6 }}
    securityContext:
      {{- include "piezario.containerSecurity" $root | nindent 6 }}
volumes:
  {{- include "piezario.filesVolume" $root | nindent 2 }}
  - name: work
    emptyDir: {}
  - name: tmp
    emptyDir: {}
  - name: script
    configMap:
      name: {{ include "piezario.fullname" $root }}-backup-script
  - name: rclone
    secret:
      secretName: {{ $root.Values.existingSecret }}
      items:
        - key: backup-remote
          path: rclone.conf
{{- end }}

{{- define "piezario.backupEnv" -}}
- name: PGHOST
  value: {{ include "piezario.postgresHost" . | quote }}
- name: PGPORT
  value: {{ .Values.postgresql.port | quote }}
- name: PGUSER
  value: {{ .Values.postgresql.username | quote }}
- name: PGDATABASE
  value: {{ .Values.postgresql.database | quote }}
- name: PGPASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.existingSecret }}
      key: postgres-password
- name: REMOTE
  value: {{ required "backup.remote is required when backups are on" .Values.backup.remote | quote }}
- name: KEEP_DAYS
  value: {{ .Values.backup.keepDays | quote }}
- name: DUMP
  value: {{ .Values.backup.restore.dump | quote }}
- name: WORK
  value: /work
- name: FILES
  value: /data/files
- name: RCLONE_CONF
  value: /rclone/rclone.conf
- name: HOME
  value: /tmp
{{- end }}

{{- define "piezario.backupMounts" -}}
- name: files
  mountPath: /data/files
  readOnly: {{ .filesReadOnly }}
- name: work
  mountPath: /work
- name: tmp
  mountPath: /tmp
- name: script
  mountPath: /scripts
- name: rclone
  mountPath: /rclone
  readOnly: true
{{- end }}

{{/* How the worker starts customizer runs (FR-275, NFR-011). */}}
{{- define "piezario.customizerEnv" -}}
{{- $c := .Values.customizer -}}
- name: CUSTOMIZER_RUNNER
  value: {{ ternary "kubernetes" "off" $c.enabled | quote }}
- name: CUSTOMIZER_RUNTIMES
  value: {{ $rt := dict }}{{ range $k, $v := $c.runtimes }}{{ $_ := set $rt $k (printf "%s/%s:%s" $.Values.image.registry $v.repository (required (printf "customizer.runtimes.%s.tag" $k) $v.tag)) }}{{ end }}{{ toJson $rt | quote }}
- name: CUSTOMIZER_DEFAULT_RUNTIME
  value: {{ $c.defaultRuntime | quote }}
- name: CUSTOMIZER_TIMEOUT_SECONDS
  value: {{ $c.timeoutSeconds | quote }}
- name: CUSTOMIZER_CPU
  value: {{ $c.cpu | quote }}
- name: CUSTOMIZER_MEMORY
  value: {{ $c.memory | quote }}
- name: CUSTOMIZER_FILES_CLAIM
  value: {{ include "piezario.fullname" . }}-files
{{- end }}
