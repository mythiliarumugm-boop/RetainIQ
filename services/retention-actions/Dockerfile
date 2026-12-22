# Build with the Maven wrapper, run on a slim JRE.
FROM eclipse-temurin:21-jdk AS build
WORKDIR /build
COPY .mvn .mvn
COPY mvnw pom.xml ./
RUN chmod +x mvnw && ./mvnw -q -B dependency:go-offline
COPY src src
RUN ./mvnw -q -B package -DskipTests

FROM eclipse-temurin:21-jre
WORKDIR /srv
RUN useradd --create-home actions
COPY --from=build /build/target/retention-actions-*.jar app.jar
USER actions
EXPOSE 8081
# Cap the heap for small hosts (Render free tier: 512 MB).
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=70", "-jar", "app.jar"]
