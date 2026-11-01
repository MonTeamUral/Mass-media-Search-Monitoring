FROM maven:3.9-eclipse-temurin-17 AS build

WORKDIR /build

# зависимости отдельным слоем, чтобы при правке кода они не скачивались заново
COPY pom.xml .
RUN mvn -q -B dependency:go-offline

COPY src ./src
RUN mvn -q -B package -DskipTests

FROM eclipse-temurin:17-jre

WORKDIR /app

COPY --from=build /build/target/*.jar app.jar

EXPOSE 8081

CMD ["java", "-jar", "app.jar"]
