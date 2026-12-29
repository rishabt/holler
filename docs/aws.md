# Set up your own Holler on AWS

Everything runs in your AWS account: your server, your URL, your keys. Allow
about 20 minutes, most of it waiting. Expect roughly $30 a month, plus what your
agent spends on model usage. Check current AWS prices for your region.

## 1. Get two keys

- **GitHub**: a [fine-grained token](https://github.com/settings/personal-access-tokens) for only the repos you want, with read and write access to **Contents** and **Pull requests**.
- **Anthropic**: an API key with a spending limit.

Protect the main branch on those repos, so nothing merges without your review.

## 2. Create the stack

1. Download [`template.yaml`](../deploy/aws/template.yaml).
2. In the AWS console, open **CloudFormation > Create stack** and upload it.
3. Name it `holler`, then enter your repos and the two keys.
4. Tick the box that allows IAM resources, and create it.

It finishes in 5 to 15 minutes, once the server is answering. The **Outputs**
tab then has the three values you need.

## 3. Connect your iPhone

1. Install **ntfy** and subscribe to the topic in `Step3NtfyTopic`.
2. Open the shared Shortcut link, or [build it yourself](shortcut.md).
3. Give it the URL from `Step1Url`, and the token you get by opening `Step2Token`.
4. Say "Hey Siri, run agent", then "status". You should hear "Nothing running."

## Change things later

- **Repos or keys**: update the stack with new values, then reboot the server from the EC2 console. A reboot fails any running job.
- **Aliases, other agents, time limits**: connect with **EC2 > Connect > Session Manager**, create `/opt/holler/config/holler.toml` from the example beside it, and run `sudo systemctl restart holler`.
- **Extra tools for your tests** (Go, Java and so on): add them to `/opt/holler/Dockerfile` and restart the same way.
- **Before you update the stack**: AWS may replace the server to pick up a newer system image. Your URL and token stay the same, but job history and any files you edited on the server are lost. Keep a copy of `holler.toml`, and make Dockerfile changes in your own fork (set `HollerSource` to it).
- **Remove everything**: delete the stack. This also deletes unpushed work, job history and logs.

## If something is wrong

If the stack fails and rolls back, create it again with **Preserve successfully
provisioned resources** selected, so the server stays up for you to inspect. Then
connect with Session Manager:

```sh
sudo tail -50 /var/log/cloud-init-output.log
sudo journalctl -u holler
sudo docker logs holler
```
