FROM golang:1.26-alpine AS build
WORKDIR /src
COPY go.mod go.sum main.go ./
RUN CGO_ENABLED=0 go build -o /loadgen .
FROM alpine:3.23
COPY --from=build /loadgen /loadgen
ENTRYPOINT ["/loadgen"]
