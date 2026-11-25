# Contributor guide

A notebook recording is a directory a Python or browser reader can open
after the marimo process exits. To inspect an example without running a
notebook, open the [report fixture](../protocols/recording/fixtures/report/recording.json).
Its `weekly` and `fortnight` states address different snapshots, while
both states reference the same SVG bytes.

| Task                                               | Start here                                                         |
| -------------------------------------------------- | ------------------------------------------------------------------ |
| Set up the workspace or review a dependency update | [Development](development.md)                                      |
| Find the owner of a change                         | [Architecture](architecture.md)                                    |
| Change host discovery, permissions, or lifecycle   | [Host communication](architecture/live-transport-and-processes.md) |
| Change cross-language input equality               | [Portable JSON](architecture/portable-json.md)                     |
| Change recording files or extension data           | [Recording v1](../protocols/recording/README.md)                   |
| Choose a regression test                           | [Validation](validation.md)                                        |
| Publish a docs page                                | [Documentation system](documentation.md)                           |
| Publish or recover a package release               | [Releasing](releasing.md)                                          |
| Discuss a host or cache capability upstream        | [Design proposals](proposals/README.md)                            |

For the application workflow, start with the [quickstart](../docs/guide/getting-started.md).
