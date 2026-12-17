FROM golang:1.26-alpine AS build
WORKDIR /src
COPY go.mod *.go ./
RUN CGO_ENABLED=0 go build -o /fake-llm .
FROM alpine:3.23
COPY --from=build /fake-llm /fake-llm
ENTRYPOINT ["/fake-llm"]
