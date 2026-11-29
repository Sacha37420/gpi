#!/bin/bash

export SPRING_DATASOURCE_URL="jdbc:postgresql://{{{database.host}}}:{{{database.port}}}/{{{database.name}}}"
export SPRING_DATASOURCE_USERNAME="{{{database.username}}}"
export SPRING_DATASOURCE_PASSWORD="{{{database.password}}}"
export SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_ISSUER_URI="{{{url.orion}}}/auth/realms/demo"
export SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_JWK_SET_URI="{{{url.orion}}}/auth/realms/demo/protocol/openid-connect/certs"
export SPRING_SECURITY_OAUTH2_CLIENT_PROVIDER_OIDC_ISSUER_URI="{{{url.orion}}}/auth/realms/demo"
export INFO_APP_ISSUER="{{{url.orion}}}/auth/realms/demo"
export SPRING_MAIL_HOST="{{{smtp.host}}}"
export SPRING_MAIL_PORT="{{{smtp.port}}}"

mvn clean install -DskipTests=true
cd demo-presentation
mvn spring-boot:run -DskipTests=true -Dspring-boot.run.jvmArguments='-Dserver.port={{{port.api}}} -agentlib:jdwp=transport=dt_socket,server=y,suspend=n,address=*:5005'
